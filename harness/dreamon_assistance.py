"""Bounded handoff to an existing agent. This component never launches a worker."""
import json
from . import policy
from .engineering_review import project_evidence
from .state import digest, require, unique_object
from contextlib import contextmanager


def peer_uid(channel):
    """Return the user ID of the process at the other end, from the call that this platform supplies."""
    import socket
    import struct

    if hasattr(socket, "SO_PEERCRED"):
        return struct.unpack("iII", channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
    if hasattr(socket, "LOCAL_PEERCRED"):
        # struct xucred: version, user ID, group count and 16 groups. The option level of a local socket is 0.
        raw = channel.getsockopt(0, socket.LOCAL_PEERCRED, 76)
        if len(raw) < 8:
            raise ValueError("incomplete peer credentials")
        version, uid = struct.unpack_from("II", raw)
        if version != 0:
            raise ValueError("unknown version of the peer credentials")
        return uid
    raise ValueError("this platform supplies no peer credentials")


@contextmanager
def inherited_host(raw):
    """Use only a connected, unnamed socket inherited from the invoking client."""
    import os
    import socket
    from contextlib import ExitStack

    with ExitStack() as stack:
        try:
            if not (raw.isdecimal() and len(raw) <= 9 and int(raw) >= 3):
                raise ValueError
            channel = stack.enter_context(socket.socket(fileno=int(raw)))
            channel.set_inheritable(False)
            if (channel.family != socket.AF_UNIX or channel.type != socket.SOCK_STREAM
                    or channel.getsockname() or channel.getpeername()):
                raise ValueError
            if peer_uid(channel) != os.getuid():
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
        keys = sorted(digest(ref) for ref in row.get("evidence", []) if isinstance(ref, str))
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


ROLES = {"investigate": "analyst", "propose": "proposal_author", "fix": "independent_reviewer"}


def finding_key(row):
    return digest([row["area"], row["id"], row["revision"]])


def missing_items(row):
    """List each missing item of a finding with its definition, its answer field and the reason of an earlier refusal."""
    from kb.dreamon_analysis import describe_missing

    refused = (row.get("investigation") or {}).get("refused_fields") or {}
    return [dict(item, **({"earlier_answer": refused[item["field"]]} if item.get("field") in refused else {}))
            for item in describe_missing((row.get("proposal") or {}).get("missing") or [])]


SAME_CAUSE = "same_cause_as"


def answer_format(items, role=None):
    """State the typed return of one helper answer."""
    fields = {item["field"]: dict(value=item["value"], source="one locator", quote="the exact text at this source")
              for item in items if item.get("field")}
    fields[SAME_CAUSE] = dict(value="optional object with finding_id and revision of another open finding",
                             source="file and line of the first wrong decision named by both findings",
                             quote="the exact text at this source")
    return dict(
        fields=fields,
        claim_format=dict(version=1, role=role, claims=[dict(
            target="finding ID and revision", field="one requested field", value="source-supported candidate",
            source="permitted locator", quote="exact source text", conditions="applicable conditions",
            competing_interpretation="alternative explanation or null",
            comparison_check="optional owner-registered failure check ID for a first-cause claim")]),
        locators=["log:SEGMENT:LINE", "PROJECT/RELATIVE/FILE:LINE", "commit:HASH", "knowledge:KB:TOOL:ID"],
        rules=["Give one source and one quoted text for each field.",
               "The quoted text starts on the named line of a file.",
               "Leave out a field without a source. The program then keeps the item as missing."])


def delivery(store, row, pending, *, state=None, include_received=False, material=False, refuse=None,
             material_offset=0, material_revision=None):
    """Offer the exact current investigation to the authorized record receiver.

    `material` adds the readable evidence. The receipt covers the question and the references, not this copy.
    """
    state = store.snapshot() if state is None else state
    if pending.get("outcome") != "awaiting_agent":
        if refuse:
            refuse(pending["outcome"])
        return None
    if request(store, row, pending["stage"], pending["question"], state=state) != pending:
        if refuse:
            refuse("request_changed")
        return None
    ident = pending["assignment"]
    if not include_received and ident in state.get("dreamon_advice", {}):
        if refuse:
            refuse("answer_received")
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
    if project_evidence(packet, texts=False) != packet:
        if refuse:
            refuse("evidence_restricted")
        return None
    items = missing_items(row)
    role = ROLES[pending["stage"]]
    result = dict(packet, receipt=digest(packet), stage=pending["stage"], role=role, missing_items=items,
                  answer_format=answer_format(items, role),
                  return_operation=dict(command="eng_sk record", envelope="dreamon_advice"),
                  read_operation=f"eng_sk /eng_sk_dreamon review --assignment {ident}")
    if "first_cause_comparison" in result["answer_format"]["fields"]:
        comparison = proposal.get("first_cause_comparison") or {}
        context = dict(target=comparison.get("target"),
                       claims={key: claim["source"] for key, claim in (comparison.get("claims") or {}).items()})
        if candidate := returned_correction(store, row, state):
            context.update({field: value for field, value in (candidate[1].get("correction")
                           or candidate[1].get("already_corrected") or {}).items() if field in ("patch_sha256", "commit")})
            if commit := context.get("commit"):
                from .dreamon_evidence import local_search

                parent = local_search(store).git("rev-parse", "--verify", commit + "^")
                if parent:
                    context["checkpoint"] = parent.strip()
        if project_evidence(context, texts=False) == context:
            result["first_cause_comparison"] = context
    if material:
        from .dreamon_evidence import local_search
        result["material"] = dict(local_search(store).material(row, offset=material_offset, expected=material_revision),
                                  searches=((row.get("investigation") or {}).get("local_search") or {}).get("searches", []))
        checked = project_evidence(result["material"], texts=False)
        if checked != result["material"]:
            result["material"] = dict(checked or {}, withheld="a mark of the owner permits no use of a part of the evidence")
        result = with_warnings(store, result, SHOWN_FIELDS)
    return result


def with_warnings(store, value, names):
    """Add the list `warnings` with each line of the named fields that can hold a private value. The fields stay complete."""
    from .capture import private_warnings

    found = private_warnings({name: value[name] for name in names}, store.project)
    return dict(value, warnings=found) if found else value


SHOWN_FIELDS = ("question", "evidence_references", "missing_items")


def pending_deliveries(store, rows, *, state=None):
    from . import dreamon_run

    state = store.snapshot() if state is None else state
    candidates = [row for row in rows if any(req.get("outcome") == "awaiting_agent" for req in row.get("assistance", ()))]
    if not candidates:
        return []
    current = dreamon_run.evidence(store, sorted({row["area"] for row in candidates}), state, False, [])
    state = store.snapshot()
    return [with_warnings(store, packet, SHOWN_FIELDS) for row in candidates for pending in row.get("assistance", ())
            if _matches_finding(row, current.get((row["area"], row["id"])))
            and (packet := delivery(store, row, pending, state=state)) is not None]


def contribution(store, row, pending, answer, *, delegated=None):
    """Validate an advisory return against the current owner, revision and references."""
    require(pending.get("outcome") == "awaiting_agent" and
            request(store, row, pending["stage"], pending["question"]) == pending, "stale assignment")
    require(type(answer) is dict and answer.get("assignment") == pending["assignment"]
            and answer.get("revision") == row["revision"], "wrong assignment or revision")
    typed = answer.get("fields")
    require("fields" not in answer or type(typed) is dict, "the answer fields need an object")
    # The check of each typed field reads its own marks.
    require(project_evidence(plain := {key: value for key, value in answer.items() if key != "fields"}, texts=False) == plain,
            "restricted agent response: a field has a mark that permits no use")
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
        require(outcome != "answer" or refs or answer.get("source") or typed is not None, "answer needs evidence")
        if "source" in answer or outcome == "discovered_source":
            source = answer.get("source")
            require(isinstance(source, str) and not reported_work.outside(source), "invalid discovered source")
            fields += ("source",)
        fields += tuple(k for k in ("model", "counterexample") if k in answer)
    from . import capture, operations
    require(not (absent := [k for k in fields if not isinstance(answer[k], str)]), "the answer needs a text in the field " + ", ".join(absent))
    # A word or a value refuses nothing. DreamOn stores the complete answer, and the reply names each such line.
    warnings = capture.private_warnings(answer, store.project, (operations.PRIVATE_TEXT, reported_work.OUTSIDE))
    if "correction" in answer:
        from .dreamon_effect import HEX, _check_roles
        candidate = answer["correction"]
        require(outcome in ("answer", "discovered_source") and answer.get("source")
                and answer.get("counterexample", "").strip() and pending["stage"] in ("investigate", "propose")
                and type(candidate) is dict and set(candidate) - {"patch_path"} == {"patch_sha256", "checkpoint", "checks"}
                and ("patch_path" not in candidate or isinstance(candidate["patch_path"], str))
                and HEX.fullmatch(str(candidate["patch_sha256"])) and isinstance(candidate["checkpoint"], str)
                and len(candidate["checkpoint"]) in (40, 64)
                and all(c in "0123456789abcdef" for c in candidate["checkpoint"]),
                "invalid worker correction")
        _check_roles(candidate["checks"], scoped=True)
        fields += ("correction",)
    if "already_corrected" in answer:
        import re
        from .dreamon_effect import _check_roles
        earlier = answer["already_corrected"]
        require(outcome == "answer" and "correction" not in answer and pending["stage"] in ("investigate", "propose")
                and type(earlier) is dict and earlier.keys() - {"source", "quote", "patch_path"} in (
                    {"commit", "test"}, {"patch_sha256", "test"})
                and ("patch_path" not in earlier or "patch_sha256" in earlier and isinstance(earlier["patch_path"], str))
                and re.fullmatch(r"[a-f0-9]{64}" if "patch_sha256" in earlier else r"[a-f0-9]{40}|[a-f0-9]{64}",
                                 str(earlier.get("commit") or earlier.get("patch_sha256"))), "invalid earlier correction")
        _check_roles(dict(failure=earlier["test"]), scoped=True)
        fields += ("already_corrected",)
        from .dreamon_evidence import local_search
        line = local_search(store).check(row, earlier.get("source"), earlier.get("quote"))
        if line["result"] == "PASS" and re.match(r"(?:log|commit|knowledge):", line["locator"]):
            line = dict(reason="the source is no line of a file")
        if line.get("reason"):      # The test decides. A neighbour with a similar text can mislead the helper.
            warnings.append(dict(field="already_corrected", finding=row["id"], reason="the answer quotes no line of code that stops "
                                 f"the first failing step of this finding: {line['reason']}"))
    if delegated is not None:
        from .delegation import check_delegation
        check = check_delegation(store, delegated)
        task = delegated["receipt"]["assignment"].get("task")
        require(check["result"] == "PASS" and isinstance(task, str) and pending["assignment"] in task,
                "delegation does not establish assignment coverage")
    # The names of the assignment stand in the record under their own keys.
    other = {key: value for key, value in answer.items() if key not in fields
             and key not in ("assignment", "revision", "references", "assignment_version", "receipt")}
    checks = {}
    if typed is not None:
        require(packet is not None, "typed fields need the current assignment receipt")
        checks = check_answer(store, row, typed, issued_position(store, pending["assignment"]))
    if "claims" in answer:
        require(packet is not None and answer.get("claim_version") == 1 and answer.get("role") == ROLES[pending["stage"]]
                and isinstance(answer["claims"], list), "claim return differs from the assignment role or version")
        issued = issued_position(store, pending["assignment"])
        claim_checks = []
        for claim in answer["claims"]:
            result = dict(result="UNKNOWN", reason="claim needs the assigned finding, revision, field and applicable conditions")
            if (isinstance(claim, dict) and claim.get("target") == {"finding": row["id"], "revision": row["revision"]}
                    and isinstance(name := claim.get("field"), str)
                    and isinstance(claim.get("conditions", {}), dict)):
                given = {k: claim.get(k) for k in ("value", "source", "quote")}
                assessed = check_answer(store, row, {name: given}, issued)
                result = assessed["field_checks"].get(name, result)
            claim_checks.append(dict(claim=claim, check=result))
        checks.setdefault("finding", finding_key(row))
        checks.setdefault("group", row.get("assistance_group"))
        checks.setdefault("fields", {})
        checks.setdefault("field_checks", {})
        checks.update(claim_checks=claim_checks, issued=issued, role=answer["role"], claim_version=1)
    return dict(assignment=pending["assignment"], references=refs, authority="NONE",
                route="unverified delegation" if delegated is not None else "current agent",
                status="requires independent check", **{k:answer[k] for k in fields},
                **({"delivery_receipt": packet["receipt"], "gap_revision": packet["gap_revision"],
                    "receiver": packet["receiver"]} if packet else {}),
                **checks, **({"other_fields": other} if other else {}), **({"warnings": warnings} if warnings else {}))


def issued_position(store, ident):
    """Read the position of the sources at the first start of an assignment. An earlier version stored none."""
    from contextlib import closing
    from . import dreamon_run

    with closing(dreamon_run.database(store, False)) as db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='runs' AND type='table'").fetchone():
            return {}
        found = db.execute("""SELECT json_extract(packet.value,'$.issued')
                              FROM runs r, json_each(r.body,'$.pending_assignments') packet
                              WHERE json_extract(packet.value,'$.assignment')=? AND
                                    json_extract(packet.value,'$.issued') IS NOT NULL ORDER BY r.rowid LIMIT 1""", (ident,)).fetchone()
    return json.loads(found[0]) if found else {}


def check_answer(store, row, typed, issued=None):
    """Open the source of each typed field. Keep each refused field with its reason. The record of the answer holds its value."""
    from .dreamon_evidence import ANSWER_FIELDS, check_field, group_key, local_search

    search, named = local_search(store), None
    asked = {item["field"] for item in missing_items(row) if item.get("field")}
    results, kept, files = {}, {}, set()
    for name in sorted(typed, key=str):
        if name == SAME_CAUSE:
            field = typed[name]
            value = field.get("value") if isinstance(field, dict) else None
            if (not isinstance(value, dict) or set(value) != {"finding_id", "revision"}
                    or not all(isinstance(item, str) and item.strip() for item in value.values())
                    or value["finding_id"] == row["id"]):
                results[name] = dict(result="UNKNOWN", reason="the link needs another finding ID and its revision")
                continue
            named = search.named_files(row) if named is None else named
            locator = field.get("source")
            if not isinstance(locator, str) or locator.rpartition(":")[0] not in named:
                results[name] = dict(result="UNKNOWN", reason="the finding does not name this source file")
                continue
            results[name] = search.check(row, locator, field.get("quote"), named=named, issued=issued)
        elif name not in (*ANSWER_FIELDS, "first_cause_comparison") or name not in asked:
            label = name if name in (*ANSWER_FIELDS, "first_cause_comparison") else "unknown field"
            results[label] = dict(result="UNKNOWN", reason="the assignment does not ask for this field")
            continue
        else:
            named = search.named_files(row) if named is None else named
            if name == "first_cause_comparison":
                results[name] = check_comparison_source(search, row, typed[name], named=named, issued=issued)
            else:
                results[name] = check_field(search, row, name, typed[name], named=named, issued=issued)
        if results[name]["result"] == "PASS":
            kept[name] = {key: typed[name][key] for key in ("value", "source", "quote")}
            kept[name]["source"] = results[name]["locator"]
            files.update({results[name]["locator"].rpartition(":")[0]} & named.keys())
    for name in sorted(asked - typed.keys()):
        results[name] = dict(result="UNKNOWN", reason="the answer gives no such field")
    return dict(fields=kept, field_checks=results, issued=issued, evidence_files=sorted(files), finding=finding_key(row),
                group=group_key(row))


def field_report(saved):
    """Name each accepted field and each field that stays missing with its reason."""
    checks = saved.get("field_checks") or {}
    return dict(accepted=[dict(field=name, source=check["locator"]) for name, check in sorted(checks.items())
                          if check["result"] == "PASS"],
                missing=[dict(field=name, reason=check["reason"]) for name, check in sorted(checks.items())
                         if check["result"] != "PASS"])


def stored_report(saved):
    """The result of each typed field and the warnings of a stored answer. A repeated answer gets the same report."""
    return dict(**({"fields": field_report(saved)} if "field_checks" in saved else {}),
                **({"warnings": saved["warnings"]} if "warnings" in saved else {}))


def typed_answers(state, row):
    """Return the saved typed answers for a finding, then those for a finding with the same cause, component and check.
    With the assistance off, DreamOn uses no saved answer."""
    from .dreamon_evidence import group_key

    if settings(state, row["area"])["investigate"]["mode"] == "off":
        return []
    own, group = finding_key(row), group_key(row)
    found = [(saved["finding"] != own, ident, saved) for ident, saved in state.get("dreamon_advice", {}).items()
             if "field_checks" in saved and (saved.get("finding") == own or saved.get("group") == group)]
    return [(ident, saved) for _, ident, saved in sorted(found, key=lambda entry: entry[:2])]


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
    if not questions and not (row.get("scope") or {}).get("knowledge"):
        from .dreamon_evidence import group_text
        cause = group_text(row) or row.get("item")
        if isinstance(cause, str) and cause.strip():
            questions.append(dict(observation=None, lookup=cause.strip(),
                                  producer="project log, named files, Git history, tests and knowledge records",
                                  wake="changed finding or checked helper answer"))
    return questions


def proposal_state(row, proposal, dispositions, questions):
    """Update readiness and its continuation fingerprint from the rebuilt proposal."""
    from kb.dreamon_analysis import EFFECT_OPERATIONS, operation_assessment

    complete = bool(dispositions) and all(d["disposition"] == "VERIFIED_REMEDY" for d in dispositions)
    if (complete and not row.get("observation_gaps") and not row.get("observation_review_gaps")
            and not proposal["contradictions"]):
        wait = "verified_remedy"
    elif (operation_assessment(row, proposal, "implement")["result"] == "CONFLICT"
          or any(d["disposition"] == "CONFLICT" for d in dispositions)):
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
    if proposal.get("sources"):
        inputs.append(proposal["sources"])
    if comparison := proposal.get("first_cause_comparison"):
        inputs.append(comparison["revision"])
    if (draft := proposal.get("draft")) and draft.get("recommendation"):
        inputs.append([draft["recommendation"], draft["remedy"], draft["candidate_cause"]])
    proposal["wake_on"] = digest(inputs)
    previous = (row.get("proposal") or {}).get("assessment") or {}
    assessments = {operation: operation_assessment(
        row, proposal, operation, scoped=operation != "implement")
        for operation in ("draft", "compare_sources", "claim_economic_benefit", *EFFECT_OPERATIONS)}
    revision = digest(assessments)
    prior = previous.get("revision")
    proposal["assessment"] = dict(version=1, revision=revision, operations=assessments,
                                  previous=previous.get("previous") if revision == prior else prior)
    return wait


DERIVED = ("remedy", "checks", "dependencies", "scope")


def supplied_investigation(row):
    """Return the investigation without the items that an earlier call added from checked sources."""
    investigation = dict(row.get("investigation") or {})
    base = investigation.pop("supplied", None)
    if base is not None:
        for name in DERIVED:
            investigation.pop(name, None)
        investigation.update(base)
    for name in ("fields", "refused_fields", "field_candidates", "field_conflicts", "first_cause_comparison"):
        investigation.pop(name, None)
    return investigation


def add_fields(investigation, fields):
    """Enter checked fields in the investigation. A value that the investigation already gives stays."""
    from kb.dreamon_analysis import CAUSE_STEPS, PROPOSAL_FIELDS

    investigation["supplied"] = {name: investigation[name] for name in DERIVED if name in investigation}
    remedy = dict(investigation.get("remedy") or {})
    checks = dict(investigation.get("checks") or {})
    dependencies = investigation.get("dependencies")
    if type(dependencies) is not dict:
        # The earlier order of the steps states the same prerequisites as this map.
        dependencies = {step: list(CAUSE_STEPS[:CAUSE_STEPS.index(step)]) for step in checks if step in CAUSE_STEPS}
    dependencies = dict(dependencies)
    for name, field in fields.items():
        if name == "scope":
            investigation.setdefault("scope", field["value"])
        elif name == "first_cause":
            step = field["value"]["step"]
            investigation["reported_first_failure"] = field
            if step not in checks:
                checks[step] = dict(result="FAIL", evidence=field.get("source_evidence", [field["source"]]), applicability="required",
                                    reason=field["value"]["text"])
                if step in CAUSE_STEPS and CAUSE_STEPS.index(step) > 0:
                    dependencies[step] = list(CAUSE_STEPS[:CAUSE_STEPS.index(step)])
        elif name in PROPOSAL_FIELDS:
            remedy.setdefault(name, field["value"])
    investigation.update(remedy=remedy, checks=checks, dependencies=dependencies, fields=fields)


def check_comparison_source(search, row, field, *, named=None, issued=None):
    """Reopen the exact structured comparison at its permitted source."""
    try:
        value = json.loads(field["quote"], object_pairs_hook=unique_object)
        if type(value) is not dict or digest(value) != digest(field["value"]):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return dict(result="UNKNOWN", reason="the quotation needs the exact JSON comparison")
    if project_evidence(value, texts=False) != value:
        return dict(result="UNKNOWN", reason="the comparison source contains restricted evidence")
    return search.check(row, field.get("source"), field["quote"], named=named, issued=issued)


def _named_comparison(search, row, locator):
    """Read the current comparison from a file locator that the finding or companion names."""
    from .dreamon_evidence import FILE_REF

    match = FILE_REF.fullmatch(locator) if isinstance(locator, str) else None
    if match is None or not (line := int(match[2] or match[3] or 0)):
        return dict(result="UNKNOWN", locator=locator, reason="the comparison needs a project file and line")
    name = match[1]
    named = search.named_files(row)
    if locator in (row.get("comparison_companion_sources") or ()):
        named.setdefault(name, [])
    if reason := search.allowed_file(row, name, named):
        return dict(result="UNKNOWN", locator=locator, reason=reason)
    text = search.text(name)
    lines = text.splitlines() if text else []
    if line > len(lines):
        return dict(result="UNKNOWN", locator=locator, reason="the comparison source holds no record at this line")
    quote = lines[line - 1]
    try:
        value = json.loads(quote, object_pairs_hook=unique_object)
    except ValueError:
        return dict(result="UNKNOWN", locator=locator, reason="the source line holds no JSON comparison",
                    source_digest=digest(text.encode()))
    field = dict(source=locator, quote=quote, value=value)
    found = check_comparison_source(search, row, field, named=named)
    return dict(found, locator=locator, **({"value": value} if found["result"] == "PASS" else {}))


def _observed_cause_cases(store, state, row, scope, claims):
    """Read the recorded operation and outcome from current owner-registered checks."""
    from .dreamon_evidence import registered_checks

    named = {claim.get("comparison_check") for claim in claims.values()
             if isinstance(claim.get("comparison_check"), str)}
    if not named:
        return {}
    observations = {row["id"], *(item["id"] for item in row.get("observations", ())
                                 if item.get("scope") == scope and not item.get("unknown_scope_constraints"))}
    checks = {}
    for key, entry in registered_checks(store, state):
        run = entry.get("execution") or {}
        if (entry["observation"] in observations and entry["scope"] == scope
                and run.get("state") == "ran" and "actual" in run):
            checks[key] = dict(operation=entry["operation"], input=scope["conditions"],
                               required_output=entry["expected"], observed_result=run["actual"],
                               receipt=run["receipt"], passed=digest(entry["expected"]) == digest(run["actual"]))
    matched = [checks.get(claim.get("comparison_check")) for claim in claims.values()
               if isinstance(claim.get("comparison_check"), str)
               and claim.get("target") == dict(finding=row["id"], revision=row["revision"])]
    covered = len(matched) == len(claims) and all(matched)
    if not covered:
        return dict(result="UNKNOWN", checks=checks)
    cases = [{key: value for key, value in case.items() if key != "receipt"} for case in matched]
    same_operation = len({digest([case["operation"], case["input"]]) for case in cases}) == 1
    agrees = len({digest(case) for case in cases}) == 1
    failed = digest(cases[0]["required_output"]) != digest(cases[0]["observed_result"])
    result = "PASS" if agrees and failed else "CONFLICT" if same_operation and not agrees else "UNKNOWN"
    return dict(result=result, operation=cases[0]["operation"] if same_operation else None, checks=checks)


def _compare_first_causes(store, state, row, scope, claims, sources, checks):
    """Compare evidence about the effect without comparing explanation text for equality."""
    from kb.dreamon_analysis import RECORDED_CAUSE, first_cause_effect_key

    applicable = [item for item in claims if all(scope.get(key) in (value, None)
                                                for key, value in item["conditions"].items())]
    if len({digest(item["value"]) for item in applicable}) < 2:
        # A single current explanation still uses the ordinary cause prerequisites.
        return None
    precise = {digest(item["value"]) for item in applicable if item["value"]["step"] != RECORDED_CAUSE}
    steps = {item["value"]["step"] for item in applicable if item["value"]["step"] != RECORDED_CAUSE}
    recorded = [item for item in applicable if item["value"]["step"] == RECORDED_CAUSE]
    own_refs = {item for item in (*(row.get("refs") or ()), *(row.get("evidence") or ())) if isinstance(item, str)}
    contrary = [checks[step] for step in steps if isinstance(checks.get(step), dict)
                and checks[step].get("result") == "PASS" and checks[step].get("evidence")
                and (checks[step].get("applicability", "required") == "required"
                     or checks[step].get("applicability") == "conditional" and checks[step].get("applies") is True)]
    # A recorded failing operation preserves its observation. A single precise claim can explain it.
    if not contrary and len(precise) == 1 and len({digest(item["value"]) for item in recorded}) == 1 and all(
            item["origin"] == "project log" and item["source"].removeprefix("log:") in own_refs
            and not item.get("source_error") and all(scope.get(name) == value for name, value in item["conditions"].items())
            for item in recorded):
        return None
    target = dict(finding=row["id"], revision=row.get("finding_revision", row["revision"]), scope=scope)
    identified = {}
    for claim in applicable:
        pin = {name: claim.get(name) for name in ("value", "source", "quote", "source_digest", "conditions")}
        if "comparison_check" in claim:
            pin["comparison_check"] = claim["comparison_check"]
        key = digest(pin)
        identified[key] = claim
    checked_cases = {}
    complete_scope = all(key in scope and scope[key] == value for item in applicable
                         for key, value in item["conditions"].items())
    available = all("source_error" not in item for item in applicable)
    fields = ("operation", "input", "required_output", "observed_result", "protected_behavior", "effect")
    if complete_scope and available:
        for source in sources:
            value = source.get("value")
            if (source["result"] != "PASS" or type(value) is not dict or value.get("target") != target
                    or not (effect := first_cause_effect_key(patch_sha256=value.get("patch_sha256"),
                                                             commit=value.get("commit"), checkpoint=value.get("checkpoint")))
                    or type(cases := value.get("cases")) is not dict or not cases or not cases.keys() <= identified.keys()
                    or any(type(case) is not dict or set(case) != set(fields) or any(
                        item is None for item in case.values())
                           for case in cases.values())):
                continue
            for key, case in cases.items():
                checked_cases.setdefault(effect, {}).setdefault(key, []).append(case)
    comparisons = {}
    for effect, cases in checked_cases.items():
        compared = [case for readings in cases.values() for case in readings]
        same_operation = len({digest([case["operation"], case["input"]]) for case in compared}) == 1
        agrees = len({digest(case) for case in compared}) == 1
        fields_agree = agrees and cases.keys() == identified.keys()
        comparisons[effect] = "CONFLICT" if same_operation and not agrees else "PASS" if fields_agree else "UNKNOWN"
    observed = _observed_cause_cases(store, state, row, scope, identified) if complete_scope and available else {}
    result = dict(target=target, claims=identified, sources=sources, effects=comparisons, observed=observed,
                  precise_steps=sorted(steps), contrary_checks=contrary,
                  conflict=bool(contrary and complete_scope and available))
    return dict(result, revision=digest(result))


def checked_fields(store, state, row, missing, facts, investigation, *, search=None):
    """Join the recorded facts and the typed answers whose sources still hold the quoted text."""
    from kb.dreamon_analysis import RECORDED_CAUSE, describe_missing
    from .dreamon_evidence import local_search

    asked = {item["field"] for item in describe_missing(missing) if item.get("field")}
    fields, refused, candidates = {}, {}, {}
    search, named = search if search is not None else local_search(store), None
    comparison_sources = []
    for fact in facts:
        name = fact["field"]
        if name != "first_cause" and name not in asked:
            continue
        found = search.check(row, fact["source"], fact["quote"])
        if found["result"] == "PASS" or name == "first_cause":
            candidates.setdefault(fact["field"], []).append(dict(
                {key: fact[key] for key in ("value", "source", "quote")}, origin="project log",
                conditions=fact.get("conditions") or {},
                **(dict(source_digest=found["source_digest"]) if found["result"] == "PASS"
                   else dict(source_error=found["reason"]))))
    for ident, saved in typed_answers(state, row):
        for name, check in saved["field_checks"].items():
            if check["result"] != "PASS" and name in asked and saved["finding"] == finding_key(row):
                refused[name] = check["reason"]
        checked_claims = [(entry["claim"]["field"], dict(
            entry["claim"], source=entry["check"]["locator"], source_digest=entry["check"].get("source_digest")))
                          for entry in saved.get("claim_checks", ()) if entry["check"]["result"] == "PASS"]
        for name, field in [*saved["fields"].items(), *checked_claims]:
            if name not in asked and name not in ("first_cause", "first_cause_comparison"):
                continue
            if named is None:
                named = search.named_files(row)
            # Each source stands open again here, because a file can change after the answer.
            available = {**named, **dict.fromkeys(saved.get("evidence_files", ()), [])}
            issued = saved.get("issued", {})
            if name == "first_cause_comparison":
                if saved["finding"] == finding_key(row):
                    found = check_comparison_source(search, row, field, named=available, issued=issued)
                    comparison_sources.append(dict(found, locator=field["source"],
                                                   **({"value": field["value"]} if found["result"] == "PASS" else {})))
                continue
            found = search.check(row, field["source"], field["quote"], named=available, issued=issued)
            if name == "first_cause":
                prior = field.get("source_digest") or saved["field_checks"].get(name, {}).get("source_digest")
                if found["result"] == "PASS" and prior and prior != found.get("source_digest"):
                    found = dict(result="UNKNOWN", reason="the first-cause source revision changed")
                source = dict(source_digest=prior or found.get("source_digest"))
                if found["result"] != "PASS":
                    source["source_error"] = found["reason"]
                candidates.setdefault(name, []).append(dict(field, origin="helper answer", assignment=ident,
                                                           conditions=field.get("conditions") or {}, **source))
                continue
            if found["result"] == "PASS":
                candidates.setdefault(name, []).append(dict(field, origin="helper answer", assignment=ident,
                                                           conditions=field.get("conditions") or {}))
            else:
                refused[name] = found["reason"]
    contradictions = []
    scope = row.get("scope") or investigation.get("scope") or {}
    for name, options in candidates.items():
        if name == "first_cause":
            continue
        applicable = [item for item in options if all(scope.get(key) in (value, None)
                                                     for key, value in item["conditions"].items())]
        groups = {}
        for item in applicable:
            groups.setdefault(digest(item["conditions"]), []).append(item)
        disagreements = [group for group in groups.values() if len({digest(item["value"]) for item in group}) > 1]
        for conflict in disagreements:
            contradictions.append(dict(field=name, target=dict(finding=row["id"], revision=row["revision"]),
                                       conditions=conflict[0]["conditions"], claims=conflict))
        if applicable and len({digest(item["value"]) for item in applicable}) == 1:
            fields[name] = applicable[0]
        elif applicable:
            refused[name] = "the candidate claims disagree or require different conditions"
    if claims := candidates.get("first_cause"):
        scope = scope or fields.get("scope", {}).get("value") or {}
        locators = investigation.get("cause_comparison_sources") or ()
        if isinstance(locators, list):
            comparison_sources.extend(_named_comparison(search, row, locator) for locator in locators)
        comparison = _compare_first_causes(store, state, row, scope, claims, comparison_sources,
                                           investigation.get("checks") or {})
        if comparison is not None:
            investigation["first_cause_comparison"] = comparison
            if (not comparison["conflict"] and len(comparison["precise_steps"]) <= 1
                    and ("PASS" in comparison["effects"].values() or comparison["observed"].get("result") == "PASS")):
                preferred = next((claim for claim in comparison["claims"].values()
                                  if claim["value"]["step"] != RECORDED_CAUSE), next(iter(comparison["claims"].values())))
                fields["first_cause"] = dict(preferred, source_evidence=[
                    dict(source=claim["source"], source_digest=claim["source_digest"])
                    for claim in comparison["claims"].values()])
            else:
                refused["first_cause"] = "the applicable first-cause claims need a source comparison for this effect"
        elif field := next((item for item in sorted(claims, key=lambda item: item["value"]["step"] == RECORDED_CAUSE)
                            if not item.get("source_error") and all(
                                scope.get(key) in (value, None) for key, value in item["conditions"].items())), None):
            fields["first_cause"] = field
    investigation["field_candidates"] = candidates
    investigation["field_conflicts"] = contradictions
    return fields, {name: reason for name, reason in refused.items() if name not in fields}


def refresh_cause_comparison(store, state, row, *, trial_sources=None):
    """Reopen the evidence that a patch assessment and its continuation depend on."""
    old = row.get("investigation") or {}
    proposal = row.get("proposal") or {}
    supplied = supplied_investigation(row)
    if scope := old.get("scope"):
        supplied.setdefault("scope", scope)
    if {"area", "id", "revision"} <= row.keys() and policy_allows(store, state):
        from .dreamon_evidence import local_search

        search = None
        if trial_sources:
            from .dreamon_evidence import LocalSearch

            class BaselineSearch(LocalSearch):
                def text(self, name):
                    # The guarded in-place trial checks that only the exact patch changed these files.
                    return trial_sources[name] if name in trial_sources else super().text(name)

            search = BaselineSearch(store)
        facts = own_cause_facts(search or local_search(store), row)
        current = {fact["source"] for fact in facts}
        facts.extend(dict(claim, field="first_cause") for claim in (old.get("field_candidates") or {}).get("first_cause", ())
                     if claim["origin"] == "project log" and claim["source"] not in current)
        checked_fields(store, state, row, (), facts, supplied, search=search)
    comparison = supplied.get("first_cause_comparison")
    if comparison is None and (comparison := old.get("first_cause_comparison")):
        # Loss of access or current sources cannot clear an existing comparison requirement.
        comparison = dict(comparison, conflict=False, effects={}, sources=[], observed={})
        comparison["revision"] = digest({key: value for key, value in comparison.items() if key != "revision"})
    return dict(row, investigation=dict(old, first_cause_comparison=comparison),
                **(dict(proposal=dict(proposal, first_cause_comparison=comparison)) if proposal else {}))


def own_cause_facts(search, row):
    """Reopen only a finding's own log references, including when its ordinary proposal is complete."""
    from .dreamon_evidence import recorded_facts

    refs = search.own_refs(row)
    if not refs:
        return []
    try:
        records = search.log().records
    except (OSError, ValueError):
        return []
    return [fact for fact in recorded_facts(row, {ref: records[ref] for ref in refs if ref in records},
                                            all_candidates=True) if fact["field"] == "first_cause"]


def lost_source(store, state, row):
    """Return the first field of a complete proposal whose source no longer holds its quoted text, or None."""
    from .dreamon_evidence import local_search

    fields = (row.get("investigation") or {}).get("fields") or {}
    if not fields:
        return None
    answers, search, named = dict(typed_answers(state, row)), local_search(store), None
    for name, field in fields.items():
        saved = answers.get(field.get("assignment"))
        if field.get("origin") == "helper answer" and saved is None:
            return name         # The user stopped the assistance, so the answer has no use now.
        if not field.get("source") or not field.get("quote"):
            continue
        named = search.named_files(row) if named is None else named
        found = search.check(row, field["source"], field["quote"],
                             named={**named, **dict.fromkeys((saved or {}).get("evidence_files", ()), [])},
                             issued=saved.get("issued", {}) if saved else None)
        if found["result"] != "PASS":
            return name
    return None


CORRECTION = ("Write the smallest correction and one test that fails before it and passes after it. When the present code already "
              "holds the correction, return its commit and its test as `already_corrected`.")


def returned_correction(store, row, state=None):
    """Return the assignment ID and the answer of the newest returned patch or earlier correction that no run tried, or None."""
    state = store.snapshot() if state is None else state
    tried, advice, modes = row.get("corrections") or {}, state.get("dreamon_advice", {}), settings(state, row["area"])
    waiting = (row.get("comparison_wait") or {}).get("assignment")
    for req in reversed(row.get("assistance") or ()):
        saved = advice.get(ident := req.get("assignment")) or {}
        if ((waiting is None or waiting == ident) and (saved.get("correction") or saved.get("already_corrected"))
                and ident not in tried and modes[req["stage"]]["mode"] == "on"):
            return ident, saved
    return None


def correction_question(store, row):
    """Name the reason of the last refused correction, so the next helper changes the patch."""
    if not row.get("corrections"):
        return CORRECTION
    reason = list(row["corrections"].values())[-1]["reason"].replace(str(store.project) + "/", "")
    return f"{CORRECTION} DreamOn refused correction {len(row['corrections'])}: {reason}"


def item_question(proposal):
    """Name the missing items that a helper can supply. The question changes with the items and the answer count."""
    from kb.dreamon_analysis import describe_missing

    names = [item["item"] for item in describe_missing(proposal["missing"]) if item.get("field")]
    if not names:
        return "compare alternatives against the protected behavior"
    question = "Supply each missing item with its source: " + "; ".join(names) + "."
    return question


def investigate(store, row, *, retrieval=None, groups=None, correct=None):
    """Apply current observations and checked advice to the same scoped proposal.

    `groups` maps `dreamon_evidence.group_key` to the open assignment of another finding. A finding of the same group
    then waits for that assignment and receives no assignment of its own. `correct` is the command `run` or `propose` when
    a run may commit a correction. The question then asks for the patch and its failing test. A complete proposal needs
    a patch only in a run.
    """
    from kb.dreamon_analysis import _observation_dispositions, propose
    from .dreamon_evidence import finalize_checks, group_key, local_search

    state = store.snapshot()
    earlier = [req for req in row.get("assistance") or ()
               if req.get("assignment") and req.get("stage") in ("investigate", "propose")]
    given = row
    if row.get("observations"):
        row = finalize_checks(store, state, row)
        row["observation_dispositions"] = _observation_dispositions(row)
    investigation = supplied_investigation(row)
    questions = investigation_questions(row)
    if retrieval is not None:
        investigation.update(retrieval)
    investigation.update(questions=questions, input_revision=row["revision"])
    if not investigation.get("alternatives"):
        investigation["alternatives"] = ["check an existing remedy", "obtain the missing evidence"]
    investigation.setdefault("source_claims", row.get("evidence", []))
    checks = dict(investigation.get("checks") or {})
    dependencies = investigation.get("dependencies")
    if not isinstance(dependencies, dict):
        from kb.dreamon_analysis import CAUSE_STEPS

        dependencies = {step: list(CAUSE_STEPS[:index]) for index, step in enumerate(CAUSE_STEPS) if step in checks}
    investigation.update(checks=checks, dependencies=dict(dependencies))
    for item in row.get("observations", []):
        for receipt in item.get("verification_receipts", []):
            if receipt.get("properties", {}).get("applicability") == "MATCH":
                key = "execution." + digest([item["id"], receipt["evidence"]])
                investigation["checks"].setdefault(key, dict(result=receipt["result"], evidence=receipt["evidence"],
                                                              applicability="required", reason="direct caller check"))
                investigation["dependencies"].setdefault(key, [])
    if policy_allows(store, state):
        owner = digest([store.key, store.actor, store.session])
        advice = state.get("dreamon_advice", {})
        reports = [(ident, answer["text"]) for ident in (req.get("assignment") for req in earlier)
                   if isinstance(answer := advice.get(ident), dict) and answer.get("receiver") == owner
                   and isinstance(answer.get("text"), str)
                   and answer.get("gap_revision") == _gap_revision(row)]
        if reports and (leads := local_search(store).earlier_remedy_leads(row, reports)):
            investigation["earlier_remedies"] = leads
    first, = propose([dict(row, investigation=investigation)])
    fields = {}
    if row.get("valid_exception") is not True and policy_allows(store, state):
        facts = []
        # Code reads the local sources before any helper receives a question.
        if first["proposal"]["missing"]:
            search_input = dict(investigation)
            if old_search := (given.get("investigation") or {}).get("local_search"):
                search_input["local_search"] = old_search
            investigation["local_search"], facts = local_search(store).search(dict(row, investigation=search_input))
        else:
            facts = own_cause_facts(local_search(store), row)
        asked = first["proposal"]["missing"]
        fields, refused = checked_fields(store, state, row, asked, facts, investigation)
        if refused:
            investigation["refused_fields"] = refused
        if fields:
            add_fields(investigation, fields)

    def prepare():
        built, = propose([dict(row, investigation=investigation)])
        if fields:
            built["proposal"]["sources"] = {name: field["source"] for name, field in fields.items()}
        return built

    result = prepare()
    proposal = result["proposal"]
    wait = proposal_state(row, proposal, result["observation_dispositions"], questions)
    needs = wait in ("resolve_conflict", "evidence_required")
    gap_question = next((q["lookup"] for q in questions if q["wake"] == "matching journal revision"), None)
    question = gap_question or item_question(proposal)
    waiting_for_comparison = ("first-cause effect comparison" in proposal["missing"]
                              and returned_correction(store, given, state))
    if correct and not waiting_for_comparison and (wait == "evidence_required" or wait == "check_grant" and correct == "run"):
        patch = correction_question(store, row)
        question, needs = f"{patch} {question}" if wait == "evidence_required" else patch, True
    stage = "investigate" if gap_question or not proposal["first_cause"] else "propose"
    if needs:
        previous = given.get("proposal") or {}
        diagnostics = investigation.get("refused_fields") or {}
        content = digest([proposal["wake_on"], diagnostics])
        question += f" Evidence revision {content}."
        if previous.get("wake_on") == proposal["wake_on"] and diagnostics:
            question += " Open the cited source and supply the missing quotation."
    result["assistance"] = [request(store, row, name, question if needs and name == stage else None, state=state)
                            for name in ("investigate", "propose")]
    waiting = next((req for req in result["assistance"] if req.get("assignment") or req.get("confirmation")), None)
    result["assistance_group"] = group_key(row)
    if read := [ident for ident, _ in typed_answers(state, row)]:
        investigation["answers_read"] = read
        result["investigation"] = investigation
    checked_sources = []
    current = [req["assignment"] for req in result["assistance"] if req.get("assignment")]
    # An answered question can differ from the present one. Keep the use of its answer with the finding.
    past = [req for req in earlier if req["assignment"] not in current
            and req["assignment"] in state.get("dreamon_advice", {})]
    result["assistance"] += past
    for req in result["assistance"]:
        ident = req.get("assignment")
        saved = state.get("dreamon_advice", {}).get(ident)
        if not saved:
            continue
        asked = {key: value for key, value in req.items() if key not in ("reason", "fields")}
        asked["outcome"] = "awaiting_agent"
        if request(store, row, req["stage"], req["question"], state=state) != asked:
            continue
        if saved.get("delivery_receipt"):
            # The receipt covers the proposal that the finding held when the runner issued the assignment.
            packet = delivery(store, dict(row, proposal=given.get("proposal", {})), asked, state=state,
                              include_received=True)
            if packet is None or packet["receipt"] != saved["delivery_receipt"]:
                continue
            result.setdefault("assistance_receipts", []).append(dict(
                assignment=ident, receipt=packet["receipt"], revision=row["revision"],
                receiver_event="read_by_investigation", independent_outcome="UNKNOWN"))
        req["outcome"] = "advice_requires_check"
        if saved.get("outcome"):
            checked = reopen_return(store, saved, row=row)
            investigation.setdefault("return_checks", {})[ident] = checked
            accepted = [name for name, field in fields.items() if field.get("assignment") == ident]
            if result.get("assistance_receipts"):
                result["assistance_receipts"][-1]["independent_outcome"] = "PASS" if accepted else checked["result"]
            if checked.get("result") == "PASS" and "field_checks" not in saved:
                checked_sources.append({key: checked[key] for key in ("locator", "source_digest")})
            if checked.get("result") == "PASS" or accepted:
                req["outcome"] = "advice_used"
            else:
                req["reason"] = checked["reason"]
                if saved["outcome"] in ("partial", "missing_source"):
                    req["outcome"] = "partial_return"
            if "field_checks" in saved:
                req["fields"] = dict(accepted=accepted, missing=[
                    entry for entry in field_report(saved)["missing"] if entry["field"] not in accepted])
        investigation.setdefault("advice", {})[ident] = saved
        result["investigation"] = investigation

    if groups is not None and waiting is not None and waiting.get("outcome") == "awaiting_agent":
        leader = groups.get(result["assistance_group"])
        if leader is not None and leader != waiting["assignment"]:
            stage = waiting["stage"]
            waiting.clear()
            waiting.update(stage=stage, mode="on", outcome="shared_assignment", shared_assignment=leader, calls=0,
                           authority="NONE")
    if checked_sources:
        claims = investigation["source_claims"]
        if not isinstance(claims, list):
            claims = [claims] if claims is not None else []
        new = dict.fromkeys(source["locator"] for source in checked_sources)
        investigation["source_claims"] = [*claims, *(locator for locator in new if locator not in claims)]
        # Reopening bytes establishes a source locator. It does not establish a causal check.
        rebuilt = prepare()
        rebuilt["proposal"]["checked_sources"] = checked_sources
        proposal_state(row, rebuilt["proposal"], rebuilt["observation_dispositions"], questions)
        result["proposal"] = rebuilt["proposal"]
    return result


def policy_allows(store, state):
    access = policy.resolve(store, state)
    return bool(access["harness"] and "local" in access["locations"])


def reopen_return(store, answer, *, row=None):
    """Check source availability without treating the worker's text as evidence."""
    from .dreamon_evidence import COMMIT_REF, KNOWLEDGE_REF, RECORD_REF, SEGMENT, local_search

    source = answer.get("source")
    if not source:
        return dict(result="UNKNOWN", reason="no new source locator")

    def reopened(locator, value):
        return dict(result="PASS", locator=locator, source_digest=digest(value),
                    coverage="source bytes reopened; claim applicability requires a separate check")

    import re
    from pathlib import PurePosixPath

    search = local_search(store)
    name, _, line = source.partition("#") if "#" in source else source.partition(":")
    segment = SEGMENT.fullmatch(PurePosixPath(name).name)
    try:
        if segment and search.in_log(name):
            if not line.isdecimal():
                return dict(result="UNKNOWN", reason="a project log source needs the line of the record")
            source = f"log:{int(segment[1])}:{int(line)}"
        if match := RECORD_REF.fullmatch(source):
            ref = f"{match[1]}:{match[2]}"
            record = search.log().records.get(ref)
            return (dict(result="UNKNOWN", reason=f"the project log holds no record {ref}") if record is None
                    else reopened("log:" + ref, record))
        if COMMIT_REF.fullmatch(source) or KNOWLEDGE_REF.fullmatch(source):
            return dict(result="UNKNOWN", reason="this source needs a typed field with a quoted text")
        if line and not re.fullmatch(r"[1-9][0-9]*", line):
            name = source
        if search.closed(name) or any(part.startswith(".") for part in PurePosixPath(name).parts):
            return dict(result="UNKNOWN", reason="source falls outside project evidence scope")
        if search.private_place(name) and (row is None or search.allowed_file(row, name)):
            return dict(result="UNKNOWN", reason="source falls outside project evidence scope: "
                                                 "no record of the finding names this private file")
        path = store.project / name
        if path.resolve() != path or not path.is_file():
            return dict(result="UNKNOWN", reason="source unavailable at the project locator")
        return reopened(name, path.read_bytes())
    except (OSError, ValueError):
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
    require(_matches_finding(row, dreamon_run.present_finding(store, row["area"], row["id"], state=state, db=db)),
            "stale DreamOn host assignment")
    for req in row.get("assistance", ()):
        if req.get("assignment") == packet["assignment"]:
            fresh = delivery(store, row, req, state=state)
            require(fresh and fresh["receipt"] == packet["receipt"], "DreamOn assistance permission changed")
            return row, fresh
    raise ValueError("DreamOn assistance permission changed")


def _head(store):
    from . import dreamon

    found = dreamon.git(store, "rev-parse", "--verify", "HEAD")
    return found.stdout.strip() if found.returncode == 0 else None


def read_assignment(store, ident, *, material_offset=0, material_revision=None):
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
        if names := dreamon_run.same_bug(db, row):
            row = dict(row, same_bug=names)
        fresh = delivery(store, row, next(req for req in row["assistance"] if req.get("assignment") == ident), material=True,
                         material_offset=material_offset, material_revision=material_revision)
    context = {key: value for key in ("item", "check") if isinstance(value := row.get(key), str)}
    if names:
        context["same_bug"] = names
    page = fresh["material"].get("page") or {}
    if page.get("next_offset") is not None:
        page["continuation"] = f"{fresh['read_operation']} --material {page['next_offset']} {page['revision']}"
    optional = {}
    if (run.get("trigger") == "manual" and not run.get("reservation") and run.get("action") == "run"
            and fresh["stage"] in ("investigate", "propose")
            and settings(store.snapshot(), row["area"])["propose"]["mode"] == "on"):
        optional["correction_format"] = dict(patch=f"tmp/{ident}.patch",
            worker_patch=f"tmp/{ident}/PROPOSAL.patch", worker_patch_field="patch_path", authority="NONE",
            checkpoint=_head(store), test="tests.test_MODULE.CLASS.test_NAME", required=["source", "counterexample", "correction.patch_sha256", "correction.checkpoint",
                      "correction.checks.failure"],
            already_corrected=dict(commit="the complete hash of the commit that corrected this finding",
                                   test="tests.test_MODULE.CLASS.test_NAME of this commit. Each finding needs its own test",
                                   source="FILE:LINE of the present code that stops the first failing step of this finding",
                                   quote="the exact text of this line",
                                   without_commit="When the first commit of the file or of the test already holds the correction, return "
                                   "patch_sha256 in the place of commit. This patch puts the bug back and changes no test."))
    return with_warnings(store, dict(status="OK", packet=fresh, context=context, iteration=run["id"], **optional,
                return_fields={k: fresh[k] for k in ("assignment_version", "assignment", "revision", "receipt")}), ("context",))


def record_host_event(store, event, *, reconnect_only=False):
    """Record the original host's observation without treating it as effect authority."""
    from contextlib import closing
    from . import dreamon_run

    ident, receipt = event.get("assignment"), event.get("receipt")
    phase, worker = event.get("event"), event.get("worker")
    require(isinstance(ident, str) and isinstance(receipt, str)
            and phase in ("dispatching", "dispatched", "executed", "unavailable", "cancelled")
            and (phase in ("dispatching", "unavailable") or isinstance(worker, str) and worker.strip())
            and project_evidence(event, texts=False) == event, "invalid DreamOn host observation")
    with closing(dreamon_run.database(store, True)) as db:
        db.execute("BEGIN IMMEDIATE")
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
    reply = dict(status="REPORTED", assignment=ident, receipt=receipt, event=phase,
                 reconnect=phase == "dispatching" and repeated, authority="NONE")
    warnings = with_warnings(store, dict(worker=worker), ("worker",)).get("warnings")
    return dict(reply, warnings=warnings) if warnings else reply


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
    if not started["reconnect"]:
        try:
            # The saved packet names the evidence. The helper also receives its readable text.
            packet = dict(packet, material=read_assignment(store, ident)["packet"].get("material"))
        except ValueError as error:
            packet = dict(packet, material=dict(reason=str(error)))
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
    with closing(dreamon_run.database(store, True)) as db:
        db.execute("BEGIN IMMEDIATE")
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


def _present(store, row):
    """The present source of one finding. The table `inputs` saves the read of all findings while their sources stay equal."""
    from contextlib import closing
    from . import dreamon_run

    with closing(dreamon_run.database(store, False)) as db:
        return dreamon_run.present_finding(store, row["area"], row["id"], db=db)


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
                        receipt=prior["delivery_receipt"], original_return=True, applicable_now=False, **stored_report(prior))
    require(len(matches) == 1, "unknown or ambiguous assignment")
    row, req = matches[0]
    prior = store.snapshot().get("dreamon_advice", {}).get(req["assignment"])
    if prior and prior.get("delivery_receipt"):
        require(prior["delivery_receipt"] == answer.get("receipt") and prior.get("return_digest") == digest(answer)
                and prior.get("receiver") == digest([store.key, store.actor, store.session]),
                "different historical worker return")
        fresh = request(store, row, req["stage"], req["question"])
        packet = delivery(store, row, fresh, include_received=True)
        applies = (_matches_finding(row, _present(store, row))
                   and packet is not None and packet["receipt"] == prior["delivery_receipt"])
        return dict(status="REPORTED", assignment=req["assignment"], authority="NONE",
                    receipt=prior["delivery_receipt"], original_return=True, applicable_now=applies, **stored_report(prior))
    checked = contribution(store, row, req, answer, delegated=answer.get("delegation"))
    if checked.get("delivery_receipt"):
        checked["return_digest"] = digest(answer)
    # The read of the complete evidence can need more than 10 seconds. It ends before the transaction, because each other write
    # of the project state, for example of a hook, waits for the end of the transaction.
    require(_matches_finding(row, _present(store, row)), "stale finding")
    # The transaction of the project state serializes the answers. A DreamOn run can work for hours, so an answer never
    # waits for the project lock.
    with store.transaction() as state:
        require(request(store, row, req["stage"], req["question"], state=state) == req, "permission changed")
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
                            checked["host_worker"] = executed["worker"]

        replies = state.setdefault("dreamon_advice", {})
        require(replies.setdefault(req["assignment"], checked) == checked, "conflicting return")
    status = dict(status="REPORTED", assignment=req["assignment"], authority="NONE")
    if checked.get("delivery_receipt"):
        status.update(receipt=checked["delivery_receipt"], applicable_now=True,
                      independent_check="required before use")
    return dict(status, **stored_report(checked))


def has_return(store, row, *, state=None):
    """True when an answer or a confirmation exists that this finding has not used."""
    state = store.snapshot() if state is None else state
    read = (row.get("investigation") or {}).get("answers_read") or ()
    # The answer can come from another session or for another finding of the group.
    if any((saved["fields"] or saved.get("claim_checks")) and ident not in read
           for ident, saved in typed_answers(state, row)):
        return bool((row.get("proposal") or {}).get("missing"))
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
    # A run that waits for a helper holds the project lock. The state transaction protects this write, as for an answer.
    with store.transaction() as state:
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
        worker = answer.get("host_worker")
        author = remedy.get("author") or row.get("correction_author")
        if not answer.get("host_execution") or not worker or not author:
            return dict(aid, outcome="advice_requires_check"), "independent host receipt and correction author required"
        if worker == author:
            return dict(aid, outcome="advice_requires_check"), "the correction author cannot verify the same correction"
    return dict(aid, outcome="check_at_replay", evidence=digest(answer)), None


def guard_fix(store, row, aid, grant):
    current, reason = fix_review(store, row)
    require(not reason and current == aid, "review or assistance settings changed")
    if current["outcome"] == "check_at_replay":
        require(grant["checks"].get("counterexample") == row["proposal"]["remedy"]["counterexample"],
                "the agent counterexample differs from the granted replay")
