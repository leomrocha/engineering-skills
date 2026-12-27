"""Owner-scoped advice about a material gap in a current ordinary request."""

import time

from . import goal_events, operations, policy, wave_measurements
from .state import digest, require

STAGES = {"shown", "understood", "used", "rejected", "corrected", "verified"}


def _current(store, state, goal_id, request_id):
    goal = state.get("decision_goals", {}).get(goal_id)
    if not goal or not goal_events.owned(store, goal) or goal.get("status") != "ACTIVE":
        return None, None
    job = state.get("jobs", {}).get(request_id)
    refs = [row for row in goal["request_refs"] if row.get("request_id") == request_id]
    if (not job or not goal_events.owned(store, job) or len(refs) != 1
            or not operations.goal_request_pin_matches(refs[0], job)):
        return None, None
    return goal, job


def _facts(job):
    evidence = job.get("evidence") or {}
    return sorted({(row["question_id"], row["evidence_requirement"], row["status"])
                   for row in evidence.get("functional_question_gaps", [])
                   if type(row) is dict and wave_measurements._id(row.get("question_id"))
                   and wave_measurements._id(row.get("evidence_requirement"))
                   and row.get("status") in {"UNKNOWN", "FAIL", "CONFLICT"}})


def _scope(store, goal_id, request_id):
    return dict(project=store.key, actor=store.actor, session=store.session,
                goal_id=goal_id, request_id=request_id)


def _binding(scope, goal, job, facts):
    return digest([scope, goal["revision"], job["input_digest"], job.get("revision"), facts])


def run(store, goal_id, request_id, *, notice_id=None, stage=None, evidence_id=None):
    """Offer one safe read. Store acknowledged lifecycle events without altering work authority."""
    require(wave_measurements._id(goal_id) and wave_measurements._id(request_id), "feedback requires a goal and request ID")
    require((stage is None and notice_id is None and evidence_id is None)
            or (stage in STAGES and wave_measurements._id(notice_id) and wave_measurements._id(evidence_id)),
            "feedback acknowledgment requires a notice, stage and evidence ID")
    scope = _scope(store, goal_id, request_id)
    with store.transaction() as state:
        require(policy.resolve(store, state)["harness"], "harness off")
        notices = state.get("workflow_feedback", {})
        goal, job = _current(store, state, goal_id, request_id)
        facts = _facts(job) if job else []
        fingerprint = _binding(scope, goal, job, facts) if goal and facts else None
        if stage:
            row = notices.get(notice_id)
            require(row is not None and row["scope"] == scope, "feedback notice does not belong to this caller")
            # Authority to record the receiver's statement does not attest independence or verification.
            status = "pending_independent_evidence" if stage == "verified" else "receiver_reported"
            current = notice_id == fingerprint and row.get("binding") == fingerprint
            basis = dict(notice_id=notice_id, stage=stage, evidence_id=evidence_id, status=status, current=current)
            ident = digest([notice_id, stage, evidence_id])
            prior = row["receipts"].get(ident)
            if prior:
                return dict(prior, applicable_now=current)
            receipt = dict(basis, id=ident, recorded_at=time.time())
            row["receipts"][ident] = receipt
            return dict(receipt, applicable_now=current)
        if fingerprint is None:
            return dict(status="no_actionable_discrepancy")
        first = facts[0]
        if fingerprint in notices:
            return dict(status="unchanged", notice_id=fingerprint)
        notices[fingerprint] = dict(scope=scope, goal_revision=goal["revision"], input_digest=job["input_digest"],
                                    binding=fingerprint, job_revision=job.get("revision"), gap_revision=digest(facts),
                                    receipts={}, offered_at=time.time())
        state["workflow_feedback"] = notices
        return dict(status="returned_to_caller", notice_id=fingerprint,
                    problem="A required functional question still has unresolved evidence.",
                    effect="The request cannot establish this outcome with its current evidence.",
                    source=dict(request_id=request_id, input_digest=job["input_digest"], question_id=first[0],
                                evidence_requirement=first[1], evidence_status=first[2], job_revision=job.get("revision"),
                                gap_revision=digest(facts)),
                    scope=dict(goal_id=goal_id, goal_revision=goal["revision"], request_id=request_id),
                    proposed_check=dict(operation="status", arguments=dict(request_id=request_id, detail="task")),
                    repair_authorized=False)
