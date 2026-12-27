"""Bounded handoff to an existing agent. This component never launches a worker."""
from . import policy
from .engineering_review import project_evidence
from .state import digest, require

METHODS = ("investigate", "propose", "fix")
FLAGS = {"agents": "master", **{"assist-" + stage: stage for stage in METHODS}}
KEY = "agent_assistance"


def settings(state, area):
    saved = state.get("dreamon", {}).get(KEY, {})
    local = saved.get("areas", {}).get(area, {})
    effective = {}
    for method in METHODS:
        sources = {level + "." + key: row[key]
                   for level, row in (("project", saved), ("area", local))
                   for key in ("master", method) if key in row}
        modes = tuple(sources.values())
        default = "on" if method == "fix" else "off"
        mode = ("off" if any(v not in ("ask", "on") for v in modes) else
                "ask" if "ask" in modes else "on" if modes else default)
        effective[method] = dict(mode=mode, sources=sources or {"default": default},
                                 next_action={"ask": "scoped owner confirmation", "off": "local checks only",
                                              "on": "existing agent if needed"}[mode])
    return effective


def configure(store, area, flag, mode):
    from .commands import AREAS
    require(flag in FLAGS and mode in ("on", "off", "ask") and (area is None or area in AREAS),
            "invalid assistance setting")
    with store.transaction() as state:
        require(mode == "off" or policy.resolve(store, state)["harness"], "harness off")
        saved = state.setdefault("dreamon", {}).setdefault(KEY, {})
        target = saved.setdefault("areas", {}).setdefault(area, {}) if area else saved
        target[FLAGS[flag]] = mode
        return dict(status="RECORDED", saved=saved, effective={a: settings(state, a) for a in AREAS})


def request(store, row, stage, need, *, state=None):
    """Expose only stable pointers. Evidence never becomes executable instructions."""
    state = store.snapshot() if state is None else state
    mode = settings(state, row["area"])[stage]["mode"]
    access = policy.resolve(store, state)
    if not access["harness"] or "local" not in access["locations"]:
        mode = "off"
    outcome = ("code_sufficient" if not need else "policy_off" if mode == "off" else
               "owner_confirmation" if mode == "ask" else "awaiting_agent")
    result = dict(stage=stage, mode=mode, outcome=outcome, calls=0, authority="NONE")
    if outcome in ("owner_confirmation", "awaiting_agent"):
        keys = sorted(digest(ref) for ref in row.get("evidence", []) if isinstance(ref, str)
                      and project_evidence(ref) == ref)
        ident = digest([store.key, store.actor, store.session, row["area"], row["id"], row["revision"],
                        stage, keys, need])
        if mode == "ask" and state.get("dreamon_confirmations", {}).get(ident) != digest(keys):
            return dict(result, confirmation=ident, question=need, references=keys, revision=row["revision"],
                        recipient="current agent", extra_calls=0)
        result.update(outcome="awaiting_agent", assignment=ident, references=keys, revision=row["revision"], question=need,
                      recipient="current agent", tools="existing local evidence only", extra_calls=0,
                      stop="one response or change of scope", independent_check="required before use")
    return result


def _gap_revision(row):
    return digest([row.get("observation_dispositions"), row.get("observation_gaps")])


def _matches_finding(row, current):
    return (current is not None and current["revision"] == row["revision"]
            and all(current[key] == row.get(key) for key in ("observation_dispositions", "observation_gaps")
                    if key in current))


def _issued_receipts(db, ident):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='milestones' AND type='table'").fetchone():
        return set()
    return {row[0] for row in db.execute("""
        SELECT json_extract(packet.value, '$.receipt')
        FROM milestones m, json_each(m.body, '$.delivery.pending_assignments') packet
        WHERE json_extract(packet.value, '$.assignment') = ?
    """, (ident,))}


def delivery(store, row, pending, *, state=None, include_received=False):
    """Offer the exact current investigation to the authorized record receiver."""
    state = store.snapshot() if state is None else state
    if pending.get("outcome") != "awaiting_agent":
        return None
    if request(store, row, pending["stage"], pending["question"], state=state) != pending:
        return None
    ident = pending["assignment"]
    if not include_received and ident in state.get("dreamon_advice", {}):
        return None
    proposal = row.get("proposal", {})
    decision = {key: proposal[key] for key in ("action", "disposition", "wake_on") if key in proposal}
    gap = _gap_revision(row)
    references = [dict(locator=ref, locator_digest=digest(ref)) for ref in row.get("evidence", ())
                  if isinstance(ref, str) and digest(ref) in pending["references"]]
    packet = dict(assignment_version="1", assignment=ident, area=row["area"], finding_id=row["id"],
                  revision=row["revision"], decision=decision, gap_revision=gap, question=pending["question"],
                  evidence_references=references,
                  receiver=digest([store.key, store.actor, store.session]), authority="NONE")
    if project_evidence(packet) != packet:
        return None
    return dict(packet, receipt=digest(packet),
                return_operation=dict(command="eng_sk record", envelope="dreamon_advice"))


def pending_deliveries(store, rows, *, state=None):
    from . import dreamon_run

    state = store.snapshot() if state is None else state
    candidates = [row for row in rows if any(req.get("outcome") == "awaiting_agent" for req in row.get("assistance", ()))]
    if not candidates:
        return []
    current = dreamon_run.evidence(store, sorted({row["area"] for row in candidates}), state, False, [])
    state = store.snapshot()
    return [packet for row in candidates for pending in row.get("assistance", ())
            if _matches_finding(row, current.get((row["area"], row["id"])))
            and (packet := delivery(store, row, pending, state=state)) is not None]


def contribution(store, row, pending, answer, *, delegated=None):
    """Validate an advisory return against the current owner, revision and references."""
    require(pending.get("outcome") == "awaiting_agent" and
            request(store, row, pending["stage"], pending["question"]) == pending, "stale assignment")
    require(type(answer) is dict and answer.get("assignment") == pending["assignment"]
            and answer.get("revision") == row["revision"], "wrong assignment or revision")
    require(project_evidence(answer) == answer, "restricted agent response")
    refs = answer.get("references")
    require(isinstance(refs, list) and refs and all(r in pending["references"] for r in refs),
            "no matching evidence")
    fields = ("hypothesis", "alternative", "counterexample", "consequence", "assumptions", "model")
    require(all(isinstance(answer.get(k), str) and answer[k].strip() for k in fields), "incomplete reasoning")
    packet = None
    if "assignment_version" in answer or "receipt" in answer:
        packet = delivery(store, row, pending)
        require(answer.get("assignment_version") == "1" and packet is not None
                and answer.get("receipt") == packet["receipt"], "missing or stale assignment receipt")
    from . import operations, reported_work
    require(all(not operations.private_report(answer[k]) and not reported_work.outside(answer[k])
                for k in fields), "restricted advisory text")
    if delegated is not None:
        from .delegation import check_delegation
        check = check_delegation(store, delegated)
        task = delegated["receipt"]["assignment"].get("task")
        require(check["result"] == "PASS" and isinstance(task, str) and pending["assignment"] in task,
                "delegation does not establish assignment coverage")
    return dict(assignment=pending["assignment"], references=refs, authority="NONE",
                route="unverified delegation" if delegated is not None else "current agent",
                status="requires independent check", **{k:answer[k] for k in fields},
                **({"delivery_receipt": packet["receipt"], "gap_revision": packet["gap_revision"],
                    "receiver": packet["receiver"]} if packet else {}))


def investigate(store, row):
    """Use observations first. Preserve the earlier investigation and separate competing causes."""
    from kb.dreamon_analysis import propose
    investigation = dict(row.get("investigation") or {})
    dispositions = row.get("observation_dispositions", [])
    questions = [dict(observation=d["observation_id"], lookup=d["next_fact"],
                      producer="owner check journal", wake="matching check or changed observation")
                 for d in dispositions if d.get("next_fact")]
    investigation.update(questions=questions, input_revision=row["revision"])
    if not investigation.get("alternatives"):
        investigation["alternatives"] = ["check an existing remedy", "obtain the missing evidence"]
    investigation.setdefault("source_claims", row.get("evidence", []))
    if "checks" not in investigation:
        investigation.update(checks={}, dependencies={})
        for item in row.get("observations", []):
            for receipt in item.get("verification_receipts", []):
                if receipt.get("properties", {}).get("applicability") == "MATCH":
                    key = "execution." + digest([item["id"], receipt["evidence"]])
                    investigation["checks"][key] = dict(result=receipt["result"], evidence=receipt["evidence"],
                                                        applicability="required", reason="direct caller check")
                    investigation["dependencies"][key] = []
    result, = propose([dict(row, investigation=investigation)])
    proposal = result["proposal"]
    complete = bool(dispositions) and all(d["disposition"] == "VERIFIED_REMEDY" for d in dispositions)
    if complete and not row.get("observation_gaps") and not proposal["contradictions"]:
        wait = "verified_remedy"
    elif proposal["contradictions"] or any(d["disposition"] == "CONFLICT" for d in dispositions):
        wait = "resolve_conflict"
    elif row.get("valid_exception") is True and investigation.get("reasoning") and row.get("evidence"):
        wait = "justified_no_action"
    elif proposal["action"] == "REPAIR":
        wait = "check_grant"
    elif proposal["action"] != "NO_ACTION":
        wait = "review_" + proposal["action"].lower()
    elif proposal["missing"] and set(proposal["missing"]) <= {"expected_gain", "implementation_cost", "verification_cost"}:
        wait = "observe_cost"
    else:
        wait = "evidence_required"
    proposal["disposition"] = wait
    proposal["wake_on"] = digest([row["revision"], questions, proposal["missing"]])
    needs = wait in ("resolve_conflict", "evidence_required")
    result["assistance"] = [
        request(store, row, "investigate", "identify the first unsupported decision" if needs and not proposal["first_cause"] else None),
        request(store, row, "propose", "compare alternatives against the protected behavior" if needs and proposal["first_cause"] else None)]
    state = store.snapshot()
    for req in result["assistance"]:
        ident = req.get("assignment")
        saved = state.get("dreamon_advice", {}).get(ident)
        if not saved or request(store, row, req["stage"], req["question"], state=state) != req:
            continue
        if saved.get("delivery_receipt"):
            packet = delivery(store, row, req, state=state, include_received=True)
            if packet is None or packet["receipt"] != saved["delivery_receipt"]:
                continue
            result.setdefault("assistance_receipts", []).append(dict(
                assignment=ident, receipt=packet["receipt"], revision=row["revision"],
                receiver_event="read_by_investigation", independent_outcome="UNKNOWN"))
        req["outcome"] = "advice_requires_check"
        investigation.setdefault("advice", {})[ident] = saved
        result["investigation"] = investigation

    return result


def receive(store, answer):
    """Match one handoff in the private queue. Never evaluate text as a command."""
    from contextlib import closing
    from . import dreamon_run
    from .commands import AREAS
    require(type(answer) is dict and isinstance(answer.get("assignment"), str), "missing assignment")
    with closing(dreamon_run.database(store, False)) as db:
        issued = _issued_receipts(db, answer["assignment"])
        matches = [(row, req) for row in dreamon_run.pending(db, AREAS)
                   for req in row.get("assistance", []) if req.get("assignment") == answer["assignment"]]
    if issued:
        receipt = answer.get("receipt")
        require(answer.get("assignment_version") == "1" and isinstance(receipt, str) and receipt in issued,
                "missing or stale assignment receipt")
    if not matches:
        prior = store.snapshot().get("dreamon_advice", {}).get(answer["assignment"])
        if prior and prior.get("receiver") == digest([store.key, store.actor, store.session]):
            require(prior.get("delivery_receipt") == answer.get("receipt")
                    and prior.get("return_digest") == digest(answer), "different historical worker return")
            return dict(status="REPORTED", assignment=answer["assignment"], authority="NONE",
                        receipt=prior["delivery_receipt"], original_return=True, applicable_now=False)
    require(len(matches) == 1, "unknown or ambiguous assignment")
    row, req = matches[0]
    prior = store.snapshot().get("dreamon_advice", {}).get(req["assignment"])
    if prior and prior.get("delivery_receipt"):
        require(prior["delivery_receipt"] == answer.get("receipt") and prior.get("return_digest") == digest(answer)
                and prior.get("receiver") == digest([store.key, store.actor, store.session]),
                "different historical worker return")
        fresh = request(store, row, req["stage"], req["question"])
        packet = delivery(store, row, fresh, include_received=True)
        current = dreamon_run.evidence(store, [row["area"]], store.snapshot(), False, [])
        applies = (_matches_finding(row, current.get((row["area"], row["id"])))
                   and packet is not None and packet["receipt"] == prior["delivery_receipt"])
        return dict(status="REPORTED", assignment=req["assignment"], authority="NONE",
                    receipt=prior["delivery_receipt"], original_return=True, applicable_now=applies)
    checked = contribution(store, row, req, answer, delegated=answer.get("delegation"))
    if checked.get("delivery_receipt"):
        checked["return_digest"] = digest(answer)
    with dreamon_run.dreamon.only_run(store, row["area"]), store.transaction() as state:
        require(request(store, row, req["stage"], req["question"], state=state) == req, "permission changed")
        current = dreamon_run.evidence(store, [row["area"]], state, False, [])
        require(_matches_finding(row, current.get((row["area"], row["id"]))), "stale finding")
        with closing(dreamon_run.database(store, False)) as db:
            issued = _issued_receipts(db, req["assignment"])
            if issued:
                require(checked.get("delivery_receipt") in issued, "missing or stale assignment receipt")
            if checked.get("delivery_receipt"):
                latest = [item for item in dreamon_run.pending(db, (row["area"],))
                          if item["id"] == row["id"] and item["revision"] == row["revision"]]
                require(len(latest) == 1, "stale pending assignment")
                packet = delivery(store, latest[0], req, state=state, include_received=True)
                require(packet is not None and packet["receipt"] == checked["delivery_receipt"], "stale assignment receipt")
        replies = state.setdefault("dreamon_advice", {})
        require(replies.setdefault(req["assignment"], checked) == checked, "conflicting return")
    status = dict(status="REPORTED", assignment=req["assignment"], authority="NONE")
    if checked.get("delivery_receipt"):
        status.update(receipt=checked["delivery_receipt"], applicable_now=True,
                      independent_check="required before use")
    return status


def has_return(store, row):
    state = store.snapshot()
    return any(req.get("confirmation") in state.get("dreamon_confirmations", {}) or
               req.get("assignment") in state.get("dreamon_advice", {}) and
               req.get("outcome") == "awaiting_agent" and
               request(store, row, req["stage"], req["question"], state=state) == req
               for req in row.get("assistance", ()))


def confirm(store, ident, prompt):
    """Only the interactive operator menu calls this with its own confirmation callback."""
    from contextlib import closing
    from . import dreamon_run
    from .commands import AREAS
    require(isinstance(ident, str) and len(ident) == 64, "invalid confirmation")
    with closing(dreamon_run.database(store, False)) as db:
        matches = [(row, req) for row in dreamon_run.pending(db, AREAS)
                   for req in row.get("assistance", []) if req.get("confirmation") == ident]
    require(len(matches) == 1, "unknown or ambiguous confirmation")
    row, req = matches[0]
    require(request(store, row, req["stage"], req["question"]) == req, "stale confirmation")
    if not prompt(req):
        return dict(status="CANCELLED")
    with dreamon_run.dreamon.only_run(store, row["area"]), store.transaction() as state:
        require(request(store, row, req["stage"], req["question"], state=state) == req, "permission changed")
        current = dreamon_run.evidence(store, [row["area"]], state, False, [])
        require(current.get((row["area"], row["id"]), {}).get("revision") == row["revision"], "stale finding")
        state.setdefault("dreamon_confirmations", {})[ident] = digest(req["references"])
    return dict(status="RECORDED", confirmation=ident, authority="NONE")


def fix_review(store, row, state=None):
    """Match advice to an existing protected check. The apply path must still replay it."""
    state = store.snapshot() if state is None else state
    remedy = row["proposal"].get("remedy", {})
    requested = remedy.get("requires_agent_review") is True or bool(remedy.get("independent_agent_required"))
    aid = request(store, row, "fix", "identify the protected counterexample" if requested else None, state=state)
    if not requested:
        return aid, None
    answer = state.get("dreamon_advice", {}).get(aid.get("assignment"))
    if not answer or aid["outcome"] != "awaiting_agent":
        return aid, "agent evidence required"
    if answer.get("counterexample") != remedy.get("counterexample"):
        return dict(aid, outcome="advice_requires_check"), "counterexample differs from the reviewed repair"
    if remedy.get("independent_agent_required"):
        return dict(aid, outcome="advice_requires_check"), "independent host receipt required"
    return dict(aid, outcome="check_at_replay", evidence=digest(answer)), None


def guard_fix(store, row, aid, grant):
    current, reason = fix_review(store, row)
    require(not reason and current == aid, "review or assistance settings changed")
    if current["outcome"] == "check_at_replay":
        require(grant["checks"]["counterexample"] == row["proposal"]["remedy"]["counterexample"],
                "the agent counterexample differs from the granted replay")
