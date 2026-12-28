"""Bounded handoff to an existing agent. This component never launches a worker."""
from . import policy
from .engineering_review import project_evidence
from .state import digest, require
from contextlib import contextmanager


@contextmanager
def inherited_host(raw):
    """Use only a connected, unnamed socket inherited from the invoking client."""
    import os
    import socket
    import struct
    from contextlib import ExitStack

    with ExitStack() as stack:
        try:
            if not (raw.isdecimal() and len(raw) <= 9 and int(raw) >= 3 and hasattr(socket, "SO_PEERCRED")):
                raise ValueError
            channel = stack.enter_context(socket.socket(fileno=int(raw)))
            channel.set_inheritable(False)
            if (channel.family != socket.AF_UNIX or channel.type != socket.SOCK_STREAM
                    or channel.getsockname() or channel.getpeername()):
                raise ValueError
            _, uid, _ = struct.unpack("iII", channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != os.getuid():
                raise ValueError
            channel.settimeout(10)
            host = _Host(channel, stack.enter_context(channel.makefile("rb")))
        except (ValueError, OSError):
            host = None
        yield host


class _Host:
    def __init__(self, channel, stream):
        self.channel, self.stream = channel, stream

    def _request(self, method, assignment, **fields):
        import json
        from .state import Store, unique_object

        header = dict(version=1, assignment=assignment, method=method)
        request = dict(header, project=Store().key, **fields)
        self.channel.sendall((json.dumps(request) + "\n").encode())
        line = self.stream.readline(1048577)
        try:
            if len(line) > 1048576 or not line.endswith(b"\n"):
                raise ValueError
            reply = json.loads(line.decode(), object_pairs_hook=unique_object)
            if not isinstance(reply, dict) or "result" not in reply:
                raise ValueError
            result = reply.pop("result")
            if reply != header or type(reply["version"]) is not int:
                raise ValueError
            return result
        except (ValueError, RecursionError) as error:
            raise OSError("invalid DreamOn host reply") from error

    def launch(self, packet):
        return self._request("launch", packet["assignment"], packet=packet)

    def lookup(self, assignment):
        return self._request("lookup", assignment)

    def cancel(self, assignment, worker):
        return self._request("cancel", assignment, worker=worker)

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
        default = "on"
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
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='runs' AND type='table'").fetchone():
        return set()
    ordinary = {row[0] for row in db.execute("""
        SELECT json_extract(packet.value, '$.receipt')
        FROM runs r, json_each(r.body, '$.pending_assignments') packet
        WHERE json_extract(packet.value, '$.assignment') = ?
    """, (ident,))}
    return ordinary | _milestone_receipts(db, ident)


def _milestone_receipts(db, ident):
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
                  revision=row["revision"], decision=decision,
                  gap_revision=gap, question=pending["question"],
                  evidence_references=references,
                  receiver=digest([store.key, store.actor, store.session]), authority="NONE")
    if project_evidence(packet) != packet:
        return None
    return dict(packet, receipt=digest(packet), stage=pending["stage"],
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
    from . import reported_work

    refs = answer.get("references", [])
    require(isinstance(refs, list) and all(r in pending["references"] for r in refs),
            "no matching evidence")
    packet = None
    if "assignment_version" in answer or "receipt" in answer:
        packet = delivery(store, row, pending)
        require(answer.get("assignment_version") == "1" and packet is not None
                and answer.get("receipt") == packet["receipt"], "missing or stale assignment receipt")
    outcome = answer.get("outcome")
    if outcome in (None, "awaiting_agent"):
        fields = ("hypothesis", "alternative", "counterexample", "consequence", "assumptions", "model")
        require(refs and all(isinstance(answer.get(k), str) and answer[k].strip() for k in fields),
                "incomplete reasoning or no matching evidence")
    else:
        require(packet is not None and outcome in ("answer", "partial", "discovered_source", "missing_source"),
                "invalid typed return")
        fields = ("outcome", "text")
        require(isinstance(answer.get("text"), str) and answer["text"].strip(), "missing return text")
        require(outcome != "answer" or refs or answer.get("source"), "answer needs evidence")
        if "source" in answer or outcome == "discovered_source":
            source = answer.get("source")
            require(isinstance(source, str) and project_evidence(source) == source
                    and not reported_work.outside(source), "invalid discovered source")
            fields += ("source",)
        fields += tuple(k for k in ("model", "counterexample") if k in answer)
    from . import operations
    require(all(isinstance(answer[k], str) and not operations.private_report(answer[k])
                and not reported_work.outside(answer[k]) for k in fields), "restricted advisory text")
    if "correction" in answer:
        from .dreamon_effect import HEX, _check_roles
        candidate = answer["correction"]
        require(outcome in ("answer", "discovered_source") and answer.get("source")
                and answer.get("counterexample", "").strip() and pending["stage"] in ("investigate", "propose")
                and type(candidate) is dict and set(candidate) == {"patch_sha256", "checkpoint", "checks"}
                and HEX.fullmatch(str(candidate["patch_sha256"])) and isinstance(candidate["checkpoint"], str)
                and len(candidate["checkpoint"]) in (40, 64)
                and all(c in "0123456789abcdef" for c in candidate["checkpoint"]),
                "invalid worker correction")
        _check_roles(candidate["checks"], scoped=True)
        fields += ("correction",)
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


def investigation_questions(row):
    """Describe each scoped evidence question before opening the local reader."""
    questions = [dict(observation=d["observation_id"], lookup=d["next_fact"],
                      producer="owner check journal", wake="matching check or changed observation")
                 for d in row.get("observation_dispositions", ()) if d.get("next_fact")]
    for gap in row.get("observation_gaps", ()):
        ref = gap.get("log_ref")
        questions.append(dict(observation=ref, lookup=(
            f"Find the owned journal revision for log reference {ref}. "
            f"Current gap: {gap['reason']}. Return the matching source or the reason it is missing."
        ), producer="owner check journal", wake="matching journal revision"))
    return questions


def proposal_state(row, proposal, dispositions, questions):
    """Update readiness and its continuation fingerprint from the rebuilt proposal."""
    complete = bool(dispositions) and all(d["disposition"] == "VERIFIED_REMEDY" for d in dispositions)
    if complete and not row.get("observation_gaps") and not proposal["contradictions"]:
        wait = "verified_remedy"
    elif proposal["contradictions"] or any(d["disposition"] == "CONFLICT" for d in dispositions):
        wait = "resolve_conflict"
    elif row.get("valid_exception") is True and proposal.get("reasoning") and row.get("evidence"):
        wait = "justified_no_action"
    elif proposal["action"] == "REPAIR":
        wait = "check_grant"
    elif proposal["action"] != "NO_ACTION":
        wait = "review_" + proposal["action"].lower()
    else:
        wait = "evidence_required"
    proposal["disposition"] = wait
    inputs = [row["revision"], questions, proposal["missing"]]
    execution = [check for check in proposal["cause_checks"] if check["step"].startswith("execution.")]
    if execution:
        inputs.append(execution)
    if proposal.get("checked_sources"):
        inputs.append(proposal["checked_sources"])
    proposal["wake_on"] = digest(inputs)
    return wait


def investigate(store, row, *, retrieval=None):
    """Apply current observations and checked advice to the same scoped proposal."""
    from kb.dreamon_analysis import _observation_dispositions, propose
    from .dreamon_evidence import finalize_checks

    state = store.snapshot()
    if row.get("observations"):
        row = finalize_checks(store, state, row)
        row["observation_dispositions"] = _observation_dispositions(row)
    investigation = dict(row.get("investigation") or {})
    questions = investigation_questions(row)
    if retrieval is not None:
        investigation.update(retrieval)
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
    wait = proposal_state(row, proposal, result["observation_dispositions"], questions)
    needs = wait in ("resolve_conflict", "evidence_required")
    gap_question = next((q["lookup"] for q in questions if q["wake"] == "matching journal revision"), None)
    result["assistance"] = [
        request(store, row, "investigate", (gap_question or "identify the first unsupported decision")
                if needs and (gap_question or not proposal["first_cause"]) else None),
        request(store, row, "propose", "compare alternatives against the protected behavior"
                if needs and proposal["first_cause"] and not gap_question else None)]
    checked_sources = []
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
        if saved.get("outcome"):
            checked = reopen_return(store, saved)
            investigation.setdefault("return_checks", {})[ident] = checked
            if result.get("assistance_receipts"):
                result["assistance_receipts"][-1]["independent_outcome"] = checked["result"]
            if checked.get("result") == "PASS":
                checked_sources.append({key: checked[key] for key in ("locator", "source_digest")})
            if checked.get("result") == "PASS" or saved["outcome"] in ("partial", "missing_source"):
                req["outcome"] = "advice_used"
        investigation.setdefault("advice", {})[ident] = saved
        result["investigation"] = investigation

    if checked_sources:
        current = investigation["source_claims"]
        if not isinstance(current, list):
            current = [current] if current is not None else []
        new = dict.fromkeys(source["locator"] for source in checked_sources)
        investigation["source_claims"] = [*current, *(locator for locator in new if locator not in current)]
        # Reopening bytes establishes a source locator. It does not establish a causal check.
        rebuilt, = propose([dict(row, investigation=investigation)])
        rebuilt["proposal"]["checked_sources"] = checked_sources
        proposal_state(row, rebuilt["proposal"], rebuilt["observation_dispositions"], questions)
        result["proposal"] = rebuilt["proposal"]
    return result



def reopen_return(store, answer):
    """Check source availability without treating the worker's text as evidence."""
    from pathlib import Path

    source = answer.get("source")
    if not source:
        return dict(result="UNKNOWN", reason="no new source locator")
    relative = Path(source)
    if relative.is_absolute() or any(
        part in {"..", ".git", ".engineering-skills", "_local", ".agents", ".codex"}
        or part.startswith(".") for part in relative.parts
    ):
        return dict(result="UNKNOWN", reason="source falls outside project evidence scope")
    path = store.project / relative
    try:
        if path.resolve() != path or not path.is_file():
            return dict(result="UNKNOWN", reason="source unavailable at the project locator")
        return dict(result="PASS", locator=source, source_digest=digest(path.read_bytes()),
                    coverage="source bytes reopened; claim applicability requires a separate check")
    except OSError:
        return dict(result="UNKNOWN", reason="source could not be reopened")



def _current_assignment(store, db, run, packet):
    """Use the same revision, stop and permission checks for a read and a dispatch."""
    from . import dreamon_run

    state = store.snapshot()
    require(not state.get("dreamon_stops", {}).get(run["id"]), "DreamOn iteration stopped")
    claim = None
    if run.get("reservation"):
        claim = dreamon_run.milestone.read(db, run["reservation"])
        require(claim and claim["runner"] == run["id"] and claim["phase"] == "started",
                "milestone no longer accepts dispatch")
    row = dreamon_run.pinned_work(db, run, claim)
    current = dreamon_run.evidence(store, [row["area"]], state, False, [])
    require(_matches_finding(row, current.get((row["area"], row["id"]))),
            "stale DreamOn host assignment")
    for req in row.get("assistance", ()):
        if req.get("assignment") == packet["assignment"]:
            fresh = delivery(store, row, req, state=state)
            require(fresh and fresh["receipt"] == packet["receipt"], "DreamOn assistance permission changed")
            return row, fresh
    raise ValueError("DreamOn assistance permission changed")


def read_assignment(store, ident):
    """Read only one pending question. A read neither reserves nor confirms a launch."""
    from contextlib import closing
    import re
    from . import dreamon_run, reported_work

    require(isinstance(ident, str) and re.fullmatch(r"[a-f0-9]{64}", ident), "invalid assignment ID")
    receiver = digest([store.key, store.actor, store.session])
    with closing(dreamon_run.database(store, False)) as db:
        matches = [(run, packet) for run in dreamon_run._runs(db, newest=True)
                   if run.get("receiver") == receiver and run.get("stop") == "assistance_pending"
                   for packet in run.get("pending_assignments", ()) if packet["assignment"] == ident]
        require(len(matches) == 1, "unknown or ambiguous host assignment")
        run, packet = matches[0]
        row, fresh = _current_assignment(store, db, run, packet)
    context = {key: value for key in ("item", "check") if isinstance(value := row.get(key), str)
               and not reported_work.outside(value) and project_evidence(value) == value}
    optional = {}
    if (run.get("trigger") == "manual" and not run.get("reservation") and run.get("action") == "run"
            and fresh["stage"] in ("investigate", "propose")
            and settings(store.snapshot(), row["area"])["propose"]["mode"] == "on"):
        optional["correction_format"] = dict(patch=f"tmp/{ident}.patch", authority="NONE",
            required=["source", "counterexample", "correction.patch_sha256", "correction.checkpoint",
                      "correction.checks.failure"])
    return dict(status="OK", packet=fresh, context=context, iteration=run["id"], **optional,
                return_fields={k: fresh[k] for k in ("assignment_version", "assignment", "revision", "receipt")})


def record_host_event(store, event, *, reconnect_only=False):
    """Record the original host's observation without treating it as effect authority."""
    from contextlib import closing
    from . import dreamon_run

    ident, receipt = event.get("assignment"), event.get("receipt")
    phase, worker = event.get("event"), event.get("worker")
    require(isinstance(ident, str) and isinstance(receipt, str)
            and phase in ("dispatching", "dispatched", "executed", "unavailable", "cancelled")
            and (phase in ("dispatching", "unavailable") or isinstance(worker, str) and worker.strip())
            and project_evidence(event) == event, "invalid DreamOn host observation")
    with dreamon_run.dreamon.only_run(store, "project"), closing(dreamon_run.database(store, True)) as db:
        receiver = digest([store.key, store.actor, store.session])
        runs = [(run, packet) for run in dreamon_run._runs(db, newest=True)
                if run.get("receiver") == receiver
                for packet in run.get("pending_assignments", ())
                if packet["assignment"] == ident and packet["receipt"] == receipt]
        require(len(runs) == 1, "unknown or ambiguous host assignment")
        run, packet = runs[0]
        events = packet.setdefault("host_events", {})
        observation = dict(worker=worker)
        repeated = phase in events
        if phase == "dispatching":
            _current_assignment(store, db, run, packet)
            if reconnect_only and not repeated:
                return dict(status="host_unavailable", reconnect=False, authority="NONE")
        if repeated:
            require(events[phase] == observation, "conflicting DreamOn host observation")
        else:
            stopped = store.snapshot().get("dreamon_stops", {}).get(run["id"])
            require(run["stop"] == "assistance_pending" or stopped and phase in ("dispatched", "executed", "cancelled"),
                    "DreamOn assignment no longer accepts host events")
            if phase in ("dispatched", "executed", "cancelled"):
                require("dispatching" in events, "host must reserve dispatch first")
                if phase in ("executed", "cancelled"):
                    require(events.get("dispatched") == observation, "worker differs from dispatch")
                if phase == "cancelled":
                    require(stopped and "executed" not in events, "assignment is not pending cancellation")
            events[phase] = observation
            packet["dispatch_state"] = phase
            dreamon_run.checkpoint(db, run)
    return dict(status="REPORTED", assignment=ident, receipt=receipt, event=phase,
                reconnect=phase == "dispatching" and repeated, authority="NONE")


def dispatch_host(store, packet, host):
    """Use a trusted host adapter outside the project lock. Never retry an uncertain launch."""
    ident = packet["assignment"]
    scope = dict(assignment=ident, receipt=packet["receipt"])
    reconnect_only = not callable(getattr(host, "launch", None))
    if reconnect_only and not callable(getattr(host, "lookup", None)):
        return dict(scope, status="host_unavailable")
    started = record_host_event(store, dict(scope, event="dispatching"), reconnect_only=reconnect_only)
    if started["status"] == "host_unavailable":
        return dict(scope, status="host_unavailable")
    method = getattr(host, "lookup" if started["reconnect"] else "launch", None)
    if not callable(method):
        return dict(scope, status="reconnect_required" if started["reconnect"] else "host_unavailable")
    if store.snapshot().get("dreamon_stops", {}).get(packet["iteration"]):
        return dict(scope, status="stopped")
    try:
        observation = method(ident if started["reconnect"] else packet)
    except OSError:
        return dict(scope, status="reconnect_required")
    if observation is None:
        return dict(scope, status="reconnect_required")
    require(isinstance(observation, dict) and observation.get("status") in
            {"unavailable", "dispatched", "executed"}, "invalid host observation")
    phase = observation["status"]
    if phase == "unavailable":
        record_host_event(store, dict(scope, event=phase))
        return dict(scope, status=phase)
    worker = observation.get("worker")
    record_host_event(store, dict(scope, event="dispatched", worker=worker))
    if store.snapshot().get("dreamon_stops", {}).get(packet["iteration"]):
        if phase == "executed":
            record_host_event(store, dict(scope, event="executed", worker=worker))
            return dict(scope, status="stopped_after_execution", worker=worker)
        return dict(scope, status="cancelled" if _cancel_pending(store, packet, worker, host) else "cancel_pending")
    if phase == "dispatched":
        return dict(scope, status=phase)
    record_host_event(store, dict(scope, event="executed", worker=worker))
    answer = observation.get("answer")
    if answer is None:
        return dict(scope, status="return_pending")
    binding = dict(scope, revision=packet["revision"], assignment_version=packet["assignment_version"])
    require(type(answer) is dict and all(answer.get(key, value) == value for key, value in binding.items()),
            "host return differs from the issued assignment")
    reply = receive(store, answer | binding)
    return dict(scope, status="returned", reply=reply, iteration=packet["iteration"],
                finding_id=packet["finding_id"])


def _cancel_pending(store, packet, worker, host):
    cancel = getattr(host, "cancel", None)
    if not callable(cancel):
        return False
    try:
        if cancel(packet["assignment"], worker) is not True:
            return False
    except OSError:
        return False
    record_host_event(store, dict(assignment=packet["assignment"], receipt=packet["receipt"],
                                  event="cancelled", worker=worker))
    return True


def stop_iteration(store, answer, *, host=None):
    """Persist a stop before requesting any host cancellation."""
    from contextlib import closing
    from . import dreamon_run

    ident = answer.get("iteration")
    require(isinstance(ident, str), "missing DreamOn iteration")
    with closing(dreamon_run.database(store, False)) as db:
        run = next(dreamon_run._runs(db, ident=ident), None)
    require(run and run.get("receiver") == digest([store.key, store.actor, store.session]),
            "the iteration belongs to another receiver")
    with store.transaction() as state:
        state.setdefault("dreamon_stops", {})[ident] = True
        state.setdefault("dreamon_stopped_findings", {})[digest([run["area"], run["item"], run["revision"]])] = ident
    remaining, reconnect = [], []
    for packet in run.get("pending_assignments", ()):
        events = packet.get("host_events", {})
        if "executed" in events or "cancelled" in events or "unavailable" in events:
            continue
        if "dispatched" in events:
            worker = events["dispatched"]["worker"]
            if not _cancel_pending(store, packet, worker, host):
                remaining.append(worker)
        elif "dispatching" in events:
            lookup = getattr(host, "lookup", None)
            found = None
            try:
                if callable(lookup):
                    found = lookup(packet["assignment"])
            except OSError:
                pass
            if (not isinstance(found, dict) or found.get("status") not in ("dispatched", "executed")
                    or not isinstance(found.get("worker"), str) or not found["worker"].strip()):
                reconnect.append(packet["assignment"])
                continue
            worker = found["worker"]
            scoped = dict(assignment=packet["assignment"], receipt=packet["receipt"], worker=worker)
            record_host_event(store, dict(scoped, event="dispatched"))
            if found["status"] == "executed":
                record_host_event(store, dict(scoped, event="executed"))
            elif not _cancel_pending(store, packet, worker, host):
                remaining.append(worker)
    return dict(status="RECORDED", iteration=ident, stopped=True, host_cancel_workers=remaining,
                host_reconnect_assignments=reconnect,
                effect_reconciliation=run["stop"] == "interrupted", authority="NONE")


def recover_stopped_iteration(store, answer):
    """Report the original effect state without resuming or repeating any effect."""
    from contextlib import closing
    from . import dreamon_effect, dreamon_run

    ident = answer.get("iteration")
    require(isinstance(ident, str), "missing DreamOn iteration")
    with dreamon_run.dreamon.only_run(store, "project"), closing(dreamon_run.database(store, False)) as db:
        state = store.snapshot()
        run = next(dreamon_run._runs(db, ident=ident), None)
        require(run and run.get("receiver") == digest([store.key, store.actor, store.session])
                and state.get("dreamon_stops", {}).get(ident), "no stopped iteration for this receiver")
        row = dict(dreamon_run.pinned_work(db, run, inactive=True), runner=ident,
                   reservation=run.get("reservation"))
        commit = None
        try:
            receipt = dreamon_effect.read_receipt(store, row)
        except FileNotFoundError:
            outcome = "no_effect_receipt"
            if row["area"] == "memory":
                from . import reported_work, workflow_usage
                name = reported_work.PREFIX + workflow_usage.ANSWER + row["id"]
                entry = reported_work.entries(state).get(name)
                if entry and reported_work.owned(store, entry) and reported_work.present(entry).get("dreamon_iteration") == ident:
                    outcome = "memory_decision_recorded"
        else:
            commit = dreamon_effect.validate_receipt(store, row, receipt)
            outcome = "verified_commit" if commit else "interrupted_effect_requires_reconciliation"
    return dict(status="REPORTED", iteration=ident, effect=outcome, commit=commit, authority="NONE")


def acknowledge_result(store, answer):
    """The original receiver acknowledges the exact durable result."""
    from contextlib import closing
    from . import dreamon_run

    ident, delivery_id, observed = (answer.get(key) for key in ("iteration", "delivery_id", "delivery_digest"))
    require(all(isinstance(value, str) for value in (ident, delivery_id, observed)),
            "incomplete DreamOn result acknowledgment")
    with dreamon_run.dreamon.only_run(store, "project"), closing(dreamon_run.database(store, True)) as db:
        run = next(dreamon_run._runs(db, ident=ident), None)
        receiver = digest([store.key, store.actor, store.session])
        require(run and run.get("receiver") == receiver, "the result belongs to another receiver")
        receipt = run.get("deliveries", {}).get(delivery_id)
        require(receipt is not None and receipt["digest"] == observed, "DreamOn result digest differs")
        repeated = receipt.get("acknowledged") is True
        if not repeated:
            receipt["acknowledged"] = True
            dreamon_run.checkpoint(db, run)
    return dict(status="REPORTED", iteration=ident, delivery_id=delivery_id, delivery_digest=observed,
                original_acknowledgment=repeated, authority="NONE")

def receive(store, answer, *, host=None):
    """Match one handoff in the private queue. Never evaluate text as a command."""
    from contextlib import closing
    from . import dreamon_run
    from .commands import AREAS
    require(type(answer) is dict, "invalid DreamOn record")
    if answer.get("event") == "stop_iteration":
        return stop_iteration(store, answer, host=host)
    if answer.get("event") == "recover_stop":
        return recover_stopped_iteration(store, answer)
    if answer.get("event") == "received_result":
        return acknowledge_result(store, answer)
    require(isinstance(answer.get("assignment"), str), "missing assignment")
    if "event" in answer:
        return record_host_event(store, answer)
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
                for run in dreamon_run._runs(db, newest=True):
                    for issued_packet in run.get("pending_assignments", ()):
                        if issued_packet["receipt"] != packet["receipt"]:
                            continue
                        require(not state.get("dreamon_stops", {}).get(run["id"]), "DreamOn iteration stopped")
                        events = issued_packet.get("host_events", {})
                        executed = events.get("executed")
                        if executed and events.get("dispatched") == executed:
                            checked["host_execution"] = digest([run["id"], packet["receipt"], executed])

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
    if remedy.get("independent_agent_required") and not answer.get("host_execution"):
        return dict(aid, outcome="advice_requires_check"), "independent host receipt required"
    return dict(aid, outcome="check_at_replay", evidence=digest(answer)), None


def guard_fix(store, row, aid, grant):
    current, reason = fix_review(store, row)
    require(not reason and current == aid, "review or assistance settings changed")
    if current["outcome"] == "check_at_replay":
        require(grant["checks"].get("counterexample") == row["proposal"]["remedy"]["counterexample"],
                "the agent counterexample differs from the granted replay")
