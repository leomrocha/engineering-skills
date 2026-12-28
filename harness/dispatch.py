"""Reserve, disclose, send once and retain uncertain attempts for reconciliation."""

from collections import defaultdict
import json
import sys
import time
from . import components, operations, providers
from .commands import slash
from .policy import resolve, vpn_state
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
        text(request[key], strict=True)
    deployment = text(request.get("deployment"), strict=True)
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
            send_handoffs=0,
            confirmed_calls=0,
            uncertain_sends=0,
            incomplete_answers=0,
        )
    )
    for record in state["attempts"].values():
        key = record["task"], record["billing"], record.get("rate_version")
        row = cohorts[key]
        row["attempts"] += 1
        row["verified"] += record["status"] == "VERIFIED"
        for field in ("send_handoffs", "confirmed_calls", "uncertain_sends"):
            count = record.get(field)
            row[field] = (
                row[field] + count
                if row[field] is not None and count is not None
                else None
            )
        row["pending"] += record["status"] in (
            "SENT",
            "UNKNOWN",
            "RESULT",
            "CLAIMED",
            "PENDING",
        )
        row["incomplete_answers"] += record.get("complete") is False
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


EXCEPTIONS = {"vision": "image-region", "procedure": "passage-extraction"}


def answer_end(reply, model):
    """The reason that the provider gives for the end of its answer, and what it says about the answer.

    A reply of an adapter without the field gives nothing."""
    if "finish_reason" not in reply:
        return {}
    reason = reply["finish_reason"]
    found = dict(finish_reason=reason, complete={"stop": True, "length": False, "content_filter": False}.get(
        reason if type(reason) is str else None))
    if reason == "length":
        found["notice"] = (f"The provider ended the answer at the output limit. The field max_output_tokens of the "
                           f"deployment {model['id']} is {model['max_output_tokens']}. The result holds the received part.")
    elif reason == "content_filter":
        found["notice"] = "A content filter of the provider ended the answer. The result holds the received part."
    elif reason is None:
        found["notice"] = "The provider gives no reason for the end of the answer. The answer can be incomplete."
    elif reason != "stop":
        found["notice"] = "The reason for the end of the answer does not say that the answer is complete."
    return found


def model_exception(request, authority):
    exception = request.get("exception")
    require(
        type(exception) is dict
        and exception.keys()
        == {
            "kind",
            "trigger",
            "deterministic_failure",
            "scope",
        }
        and EXCEPTIONS.get(request["task"]) == exception["kind"],
        "only governed image-region or passage-extraction exceptions may dispatch",
    )
    for value in exception.values():
        text(value)
    require(
        authority.get("dispatch_exception") == exception
        and authority.get("cad_request_id") == text(request["cad_request_id"], strict=True),
        "dispatch exception differs from the authorized input scope",
    )
    operations.sha256(request["evidence_digest"])


def dispatch_stage(store, state, policy, request):
    operation = request["task"]
    ref = request.get("stage_ref")
    job = state["jobs"].get(request["request_id"])
    if job and job.get("stage_ref"):
        require(
            job.get("runner") == "model"
            and job["operation"] == operation
            and job["stage_ref"] == ref,
            "request ID belongs to a governed job with a different stage or operation",
        )
    authority = operations.stage_eligibility(
        store,
        state,
        policy,
        operation,
        request["request_id"],
        digest(request["input"]),
        ref,
        mode="model",
    )
    if authority:
        model_exception(request, authority)
        require(policy["llm"], "model dispatch off")
        require(
            job
            and job.get("runner") == "model"
            and job["operation"] == operation
            and not job.get("cancel_requested")
            and job["stage_ref"] == ref
            and job["evidence_digest"] == request["evidence_digest"]
            and job["input_digest"] == digest(request["input"])
            and job["session"] == store.session
            and job["status"] in {"PENDING", "HANDED_OFF", "VERIFIED"}
            and job["policy_revision"] == operations.operation_policy(policy),
            "prepared model job required",
        )
    return authority


def reserve(store, request, resume=False):
    with store.transaction() as state:
        fingerprint = digest(request)
        policy = resolve(store, state)
        authority = dispatch_stage(store, state, policy, request)
        identity = [store.key, store.session, request["request_id"]]
        if authority:
            identity.extend([request["stage_ref"], request["evidence_digest"]])
        attempt_id = digest(identity)
        old = state["attempts"].get(attempt_id)
        if old is not None:
            require(old["fingerprint"] == fingerprint, "request ID conflict")
            if old["status"] != "HELD" or not resume:
                return old, False
            require(not old.get("effect_handoff"), "model effect already handed off")
        require(policy["harness"], "harness off")
        require_level(store, state, request)
        components.require_skills(store, state, components.ROUTER)
        route = select(state, policy, request)
        model, service = route["model"], route["service"]
        if model.get("rate_version") is not None:
            text(model["rate_version"])
        if old:
            require(old["deployment"] == model["id"], "resume would change deployment")
        goal_revisions = {goal["goal_id"]: goal["revision"]
                          for goal in operations.eligible_receipt_goals(store, state, requested_job(state, request))}
        row = dict(
            status="CLAIMED",
            **operations.operation_goal_fields(store, state, request["request_id"]),
            **(dict(claim_goal_revisions=goal_revisions) if goal_revisions else {}),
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
            calls=0,
            send_handoffs=0,
            confirmed_calls=0,
            uncertain_sends=0,
            retries=0,
            retry_limit=0,
            billing=model["billing"],
            rate_version=model.get("rate_version"),
            reservation=check_limit(state, model),
            actual_model="UNKNOWN",
            vpn=vpn_state(policy, request.get("research_scope")),
        )
        if authority:
            row.update(
                operation=request["task"],
                stage_ref=request["stage_ref"],
                runner="model",
                evidence_digest=request["evidence_digest"],
                cad_request_id=request["cad_request_id"],
                exception=request["exception"],
            )
        state["attempts"][attempt_id] = row
        return row, True


class LevelHold(ValueError):
    """A level of the owner holds a model request."""

    def __init__(self, blockers):
        super().__init__("the request waits: " + "; ".join(
            f"{row['goal_id']}: {row['reason']}" if row.get("goal_id") else row["reason"] for row in blockers))
        self.blockers = blockers


def requested_job(state, request):
    """The prepared job of a model request, or its identity without one."""
    job = state["jobs"].get(request["request_id"])
    if job and job.get("runner") == "model":
        return job
    scope = request["input"] if type(request.get("input")) is dict else {}
    return dict(request_id=request["request_id"], operation=request["task"], input_digest=digest(request["input"]),
                request=dict(input=scope, conditions=request.get("conditions") or {}), stage_ref=request.get("stage_ref") or {})


def require_level(store, state, request, attempt=None):
    job = requested_job(state, request)
    if blockers := operations.effect_blockers(store, state, job):
        raise LevelHold(blockers)
    if attempt is not None:
        try:
            operations.require_original_goal_consumer(store, state, job, attempt.get("claim_goal_revisions"), "claim")
        except ValueError as error:
            raise LevelHold([dict(reason=str(error))]) from error


def dispatch(store, request, resume=False, notify=disclose):
    """Send one model request. A level of the owner that holds it gives a reply with the level and starts no call."""
    try:
        return _dispatch(store, request, resume, notify)
    except LevelHold as held:
        state = store.snapshot()
        job = requested_job(state, request)
        reply = dict(status="BLOCKED", request_id=request["request_id"], task=request["task"], gap=str(held),
                     blockers=held.blockers)
        operations.record_owner_level(store, state, job, reply)
        return operations.with_level(store, state, job, reply)


def _dispatch(store, request, resume, notify):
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
            require(policy["harness"], "harness off")
            require_level(store, state, request, active)
            components.require_skills(store, state, components.ROUTER)
            route = select(state, policy, dict(request, deployment=row["deployment"]))
            require(
                digest(request) == active["fingerprint"],
                "request changed after disclosure",
            )
            authority = dispatch_stage(store, state, policy, request)
            if authority:
                state["jobs"][request["request_id"]]["status"] = "HANDED_OFF"
                active["effect_handoff"] = digest(
                    [store.key, key, active["input_digest"]]
                )
            active.update(status="SENT", send_handoffs=1, uncertain_sends=1)
    except Exception:
        with store.transaction() as state:
            state["attempts"][key].update(status="HELD", reservation=0)
        raise

    codex = route.get("provider", {}).get("protocol") == "codex"

    def cancelled():
        with store.transaction() as state:
            active = state["attempts"][key]
            if active.get("cancel_requested"):
                return True
            try:
                require_level(store, state, request, active)
            except LevelHold:
                return True
            return False

    sent = None
    try:
        payload = dict(
            task=row["task"],
            input=request["input"],
            attempt_id=key,
            model=row["requested_model"],
            revision=row["revision"],
            max_output_tokens=route["model"]["max_output_tokens"],
        )
        sent = time.monotonic()
        try:
            reply = providers.invoke(route, payload, cancelled)
        finally:
            # Synchronous provider time is part of elapsed effort, never an extra charge.
            provider_wait_s = time.monotonic() - sent
        require(
            type(reply) is dict and reply.get("result") is not None,
            "incomplete response",
        )
        digest(reply)
        model = reply.get("actual_model") or "UNKNOWN"
        require(model == row["requested_model"] or model == "UNKNOWN", "model mismatch")
        charge = reply.get("charge")
        if row.get("stage_ref") and not reply.get("provider_request_id"):
            charge = None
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
            confirmed_calls=1,
            uncertain_sends=0,
            calls=1,
            **answer_end(reply, route["model"]),
        )
        if charge is not None:
            changes["reservation"] = 0
    except Exception as exc:
        changes = dict(status="UNKNOWN", error=type(exc).__name__, calls=None)
        if not codex:
            changes["reason"] = operations.safe_failure(exc)["reason"]
    with store.transaction() as state:
        active = state["attempts"][key]
        if active["status"] == "SENT":
            try:
                require_level(store, state, request, active)
                dispatch_stage(store, state, resolve(store, state), request)
                require(
                    not active.get("cancel_requested") or not active.get("stage_ref"),
                    "model result arrived after withdrawal",
                )
            except (ValueError, KeyError, TypeError, OSError) as exc:
                state["quarantine"].append(dict(attempt_id=key, result=changes.get("result"), reason=str(exc),
                                                goal_revisions=active.get("claim_goal_revisions", {})))
                changes.pop("result", None)
                changes.update(status="QUARANTINED", error=str(exc))
                if active.get("stage_ref"):
                    state["jobs"][request["request_id"]]["status"] = "QUARANTINED"
            active.update(changes, elapsed_s=time.monotonic() - start)
            if sent is not None:
                active["provider_wait_s"] = provider_wait_s
            stopped = active.get("cancel_requested") and active.get("error") == "TimeoutError" and not codex
            if active["status"] == "UNKNOWN" and stopped:
                active.update(cancelled=True, notice=(
                    f"A stop order ended this call. The deployment {row['deployment']} stays enabled."))
            elif active["status"] == "UNKNOWN" and row["deployment"] in state["models"]:
                state["models"][row["deployment"]]["enabled"] = False
                state["generation"] += 1
                if not codex:
                    active.update(deployment_disabled=True, notice=(
                        f"The result of this call is unknown. The launcher disabled the deployment {row['deployment']}. "
                        f"The command eng_sk {slash('models')} enable {row['deployment']} enables it."))
        return active


def receipt_kind(evidence):
    return (
        "charge" in evidence,
        "verified" in evidence,
        evidence.get("no_effect") is True,
    )


def reconcile_stage_result(store, state, row, evidence):
    job = state["jobs"][row["request_id"]]
    try:
        policy = resolve(store, state)
        require(
            job["status"] == "HANDED_OFF"
            and not job.get("cancel_requested")
            and not row.get("cancel_requested"),
            "model result arrived after cancellation or withdrawal",
        )
        require(
            row["policy_revision"] == policy["revision"]
            and job["policy_revision"] == operations.operation_policy(policy),
            "stale model job policy",
        )
        if blockers := operations.effect_blockers(store, state, job):
            raise LevelHold(blockers)
        operations.require_original_goal_consumer(store, state, job, row.get("claim_goal_revisions"), "claim")
        operations.stage_eligibility(
            store,
            state,
            policy,
            row["operation"],
            row["request_id"],
            row["input_digest"],
            row["stage_ref"],
            mode="model",
        )
    except (ValueError, KeyError, TypeError, OSError) as exc:
        state["quarantine"].append(
            dict(
                attempt_id=row["attempt_id"], result=row.pop("result"), reason=str(exc),
                goal_revisions=row.get("claim_goal_revisions", {})
            )
        )
        row.update(status="QUARANTINED", error=str(exc))
        job.update(status="QUARANTINED", gap=str(exc))
        return
    row["status"] = "VERIFIED" if evidence["verified"] else "FAILED"
    if evidence["verified"]:
        verdict = evidence.get("engineering_verdict")
        row["engineering_verdict"] = verdict
        job.update(
            status="VERIFIED",
            output_digest=evidence["result_digest"],
            engineering_verdict=verdict,
        )
        operations.record_stage_result(
            state,
            row["stage_ref"],
            evidence["result_digest"],
            verdict,
        )


def reconcile(store, evidence):
    """Record financial receipts independently of output acceptance and never double-charge."""
    with store.transaction() as state:
        row = state["attempts"][evidence["attempt_id"]]
        require(row["session"] == store.session, "different session")
        text(evidence["receipt"])
        receipts = row.setdefault("receipts", [])
        if evidence in receipts:
            return row
        for existing in receipts:
            if existing["receipt"] != evidence["receipt"]:
                continue
            kinds = {receipt_kind(existing), receipt_kind(evidence)}
            require(
                not row.get("stage_ref")
                and kinds == {(True, False, False), (False, True, False)},
                "receipt ID conflict",
            )
        before = row["status"]
        if evidence.get("no_effect") is True or before == "CLAIMED":
            require(
                before in ("UNKNOWN", "SENT", "CLAIMED")
                and "charge" not in evidence
                and "verified" not in evidence,
                "conflicting no-effect receipt",
            )
            row.update(status="HELD", reservation=0, calls=0, uncertain_sends=0)
            row.pop("effect_handoff", None)
        else:
            require(
                before
                in ("UNKNOWN", "SENT", "RESULT", "VERIFIED", "FAILED", "QUARANTINED"),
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
                if row.get("stage_ref") and before == "RESULT":
                    reconcile_stage_result(store, state, row, evidence)
                else:
                    if row.get("stage_ref"):
                        require(
                            all(
                                prior.get("engineering_verdict")
                                == evidence.get("engineering_verdict")
                                for prior in receipts
                                if "verified" in prior
                            ),
                            "conflicting engineering verdict",
                        )
                    row["status"] = outcome
        receipts.append(evidence)
        return row
