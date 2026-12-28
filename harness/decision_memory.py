"""Read stored decisions with their reasons, record each decision of a goal, and follow the chain to each source.

`decision_events` holds the decisions of the owner. `decision_records` holds the decisions of the system. A record
enters the journal at the time of its decision, and no function changes or removes it. An absent field stays absent:
the reader gives None, names the field in `missing` and derives no reason.
"""
import json
import re
import shlex
import time

from . import flags
from .state import STAGE_JOURNAL, digest, recall_scope, require, session_option

# The order goes from the most restrictive level to the least restrictive one.
LEVELS = {"stop": 0, "ask": 1, "draft": 2, "through_stage": 3, "to_goal": 4}
DEFAULT_LEVEL = "through_stage"
ACTIONS = ("continue", "stop", "ask", "leave_out", "select")
CLAIM_FIELDS = ("value", "unit", "uncertainty", "conditions", "scope", "datum")
SAME_DECISION = ("action", "choice", "alternatives", "reason", "input", "rules", "sources", "level", "level_set_by",
                 "flags", "missing", "warnings", "goal_revision")
RULE_FIELDS = ("owner", "field", "domain", "operation", "purpose", "conditions", "exclusions", "revision")
NEEDS = ["scope", "conditions", "artifact revision", "evidence pins"]
NO_RECORD = ("the steps between the decisions of the owner; a request outside a goal can have no record, and a journal of an "
             "earlier version has none")


WITHHELD = "withheld, the text holds a path or a protected word"
CHANGED = "The record differs from its digest. Something changed it after the recording."
# Names of records. A command or a link needs them.
IDENTITY = ("id", "open", "request_id", "goal_id", "previous", "project", "actor", "session", "kind")


def status_command(store, ident, detail="decisions"):
    """The command that reads one ID: `decisions` gives its chain, `record` gives the stored record with each text."""
    return shlex.join(["eng_sk", *session_option(store.session), "status", ident,
                       "--detail", detail])


def _missing(field, affects, ident=None):
    return dict(field=field, affects=affects, **({"id": ident} if ident is not None else {}))


def _dict(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _say(value):
    return flags.NOT_RECORDED if value in (None, "", [], {}) else value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, default=str)


def _join(lines):
    """Join sentences. A recorded text that ends a sentence itself gets no second mark."""
    return "\n".join(re.sub(r"([.?!])\.$", r"\1", line) for line in lines)


# ---------------------------------------------------------------- records of the system

def record_decision(state, **fields):
    """Append one decision to the journal of an open transaction and return its record.

    A decision equal to the last one of the same request and goal appends nothing. `time` is the time of the recording.
    """
    require(fields.get("action") in ACTIONS, "unknown decision action")
    records = state.setdefault("decision_records", {})
    row = dict(dict.fromkeys((*SAME_DECISION, "request_id", "goal_id", "project", "actor", "session")), **fields)
    same = [item for item in records.values()
            if all(item.get(key) == row[key] for key in ("request_id", "goal_id", "project", "actor", "session"))]
    last = max(same, key=lambda item: item["sequence"], default=None)
    # The journal is JSON. A comparison in this form gives the same answer before and after a reading.
    if last and all(digest(last.get(key)) == digest(row[key]) for key in SAME_DECISION):
        return last
    row.update(sequence=max((item["sequence"] for item in records.values()), default=0) + 1, time=time.time(),
               previous=last["id"] if last else None)
    ident = "decision-" + digest(row)
    records[ident] = dict(row, id=ident)
    return records[ident]


def record_is_intact(record):
    return record.get("id") == "decision-" + digest({key: value for key, value in record.items() if key != "id"})


def level_record(goal, preference=None, exception=None):
    """The level that applies to a request, the kind of the record that states it, and its reference. `inherit` states none.

    A preference `stop` or `ask` of the owner holds against each exception. In the other cases the record whose scope
    has more names decides, and the exception decides between two equal scopes. The value of the goal comes last.
    """
    preference, exception = _dict(preference), _dict(exception)
    instruction = goal.get("owner_instruction_ref")
    names = len([key for key in _dict(preference.get("scope")) if key != "goal_id"])
    limit = len([key for key in exception if key not in ("preference", "endpoint_stage_id")])
    rows = [("exception", exception, instruction), ("preference", preference, preference.get("event_id")),
            ("goal", goal, instruction)]
    if names > limit or preference.get("preference") in ("stop", "ask"):
        rows[0], rows[1] = rows[1], rows[0]
    for kind, row, reference in rows:
        if row.get("preference") in LEVELS:
            return row["preference"], kind, reference
    return DEFAULT_LEVEL, "default", None


def applied_level(goal, preference=None, exception=None):
    """The level that applies to a request of a goal, and who set it."""
    level, kind, reference = level_record(goal, preference, exception)
    return level, dict(by="default") if kind == "default" else dict(by="user", reference=reference)


def record_selection(store, state, job, selected, reason, *, projection=None, goal=None, eligible_consumers=None):
    """Record in an open transaction that one stored receipt decides a request."""
    projection = _dict(projection)
    rule, rejected = _dict(projection.get("rule")), []
    level, by = applied_level(_dict(goal), projection.get("preference"))
    if projection.get("rule_choice") and not projection.get("decision_event_id"):
        reason = f"the owner rule on {rule.get('field')} gives its source the priority: {rule.get('rationale')}"
        if projection.get("rule_missing"):
            reason += f"; the request does not give: {', '.join(projection['rule_missing'])}"
    elif projection.get("decision_event_id"):
        reason = f"the owner decision {projection['decision_event_id']} selects its result"
    for row in _rows(projection.get("alternatives")):
        if row.get("outcome_digest") != projection.get("selected"):
            rejected.append(dict(id=row.get("outcome_digest"), reason="another result has the priority", sources=[
                source.get("id") for source in _rows(row.get("sources"))]))
    missing, pins = open_points(job), job_sources(selected)
    if projection.get("rule_missing"):
        missing += [_missing(name, "the scope of the owner rule") for name in projection["rule_missing"]]
    return record_decision(
        state, request_id=job.get("request_id"), goal_id=_dict(goal).get("goal_id"), goal_revision=_dict(goal).get("revision"),
        project=store.key, actor=store.actor, session=store.session, action="select", choice=selected.get("request_id"),
        alternatives=rejected, reason=reason,
        input=dict(digest=job.get("input_digest"), revision=job.get("revision"),
                   **({"eligible_consumers": eligible_consumers} if eligible_consumers else {})),
        rules=[dict(id=rule.get("field"), revision=rule.get("revision"), event_id=rule_event(state, rule))] if rule else [],
        sources=pins, level=level, level_set_by=by, missing=missing, warnings=[],
        flags=flags.flags(RESULTS.get(selected.get("status"), "UNDETERMINED"), missing, pins))


def rule_event(state, rule):
    """The event that approved one owner rule."""
    return next((row.get("event_id") for revisions in _dict(state.get("decision_rules")).values() for row in revisions
                 if digest(row.get("rule")) == digest(rule) and not row.get("withdrawal_of")), None)


def job_sources(job):
    """The evidence pins that a job holds, with the publication that each reader found."""
    found = {}
    evidence = _dict((job or {}).get("evidence"))
    for item in _rows(evidence.get("required_evidence")):
        for provision in _rows(item.get("provisions")):
            pin = _dict(provision.get("pin"))
            row = dict(pin=pin or None, publication=provision.get("publication"), locator=pin.get("locator"),
                       revision=pin.get("revision"), requirement=item.get("id"),
                       **{key: provision[key] for key in ("valid_from", "valid_until", "applicable_from", "applicable_until")
                          if provision.get(key) is not None})
            found[digest(row)] = row
    return list(found.values())


def _stated_missing(value, depth=0):
    """The missing items that a result states in its own flags or in its own list."""
    if depth > 20:
        return []
    if isinstance(value, list):
        return [item for row in value for item in _stated_missing(row, depth + 1)]
    if not isinstance(value, dict):
        return []
    held = _dict(value.get("flags"))
    own = [dict(field=str(row.get("field")), id=row.get("id"), affects=row.get("affects")) for row in _rows(held.get("missing"))]
    own += [dict(field=row, affects=None) for row in value.get("missing_evidence") or [] if isinstance(row, str)] if isinstance(
        value.get("missing_evidence"), list) else []
    return own + [item for key, row in value.items() if key != "flags" for item in _stated_missing(row, depth + 1)]


def open_points(job):
    """What is open in one request: missing items of its result, evidence without a result and an open conflict."""
    if not job:
        return []
    found = _stated_missing(job.get("result"))
    for item in _rows(_dict(job.get("evidence")).get("required_evidence")):
        if item.get("status") not in (None, "PASS", "NOT_APPLICABLE"):
            found.append(_missing("evidence", item.get("reason"), item.get("id")))
    conflict = job.get("receipt_conflict")
    if isinstance(conflict, dict) and (conflict.get("decision_required")
                                       or conflict.get("permitted_endpoint") in {"ask", "draft", "through_stage"}):
        found.append(_missing("decision on the conflict", "each result that uses this request", conflict.get("id")))
    for row in _rows(job.get("provisional_dependencies")):
        found.append(_missing("decision on the conflict", "the result of this request", row.get("conflict_id")))
    unique = {digest(row): row for row in found}
    return list(unique.values())


RESULTS = {"VERIFIED": "PASS", "FAILED": "FAIL", "CONFLICT": "CONFLICT", "BLOCKED": "UNKNOWN"}


class GoalLog(list):
    """The blockers of one goal run. Each appended row also enters the journal as a decision of the system.

    The caller appends outside a transaction. Warnings are the open points of the earlier requests of the goal: each
    later record repeats them with the request that they come from.
    """

    def __init__(self, store, goal):
        super().__init__()
        self.store, self.goal, self.level = store, goal, applied_level(goal)
        self.warnings, self.dependents = [], lambda request_id: None

    def append(self, row, action="stop"):
        super().append(row)
        self.record(action, row.get("request_id"), "wait" if action == "ask" else "stop", row["reason"],
                    input_id=row.get("choice_id"))
        self.finished(row.get("request_id"))

    def extend(self, rows):
        for row in rows:
            self.append(row, "ask")

    def record(self, action, request_id, choice, reason, *, alternatives=(), result=None, sources=(), rules=(), input_id=None):
        with self.store.transaction() as state:
            job = _dict(state["jobs"].get(request_id))
            # A decision on the whole goal rests on each request, so their open points are missing in it.
            missing = open_points(job) if request_id is not None else [
                {key: value for key, value in row.items() if key not in ("request_id", "needed_by")} for row in self.warnings]
            pins = [*job_sources(job), *sources]
            record = record_decision(
                state, request_id=request_id, goal_id=self.goal["goal_id"], goal_revision=self.goal["revision"],
                project=self.store.key, actor=self.store.actor, session=self.store.session, action=action, choice=choice,
                alternatives=list(alternatives), reason=reason,
                input=dict(digest=job.get("input_digest"), revision=job.get("revision"),
                           **({"choice_id": input_id} if input_id is not None else {})),
                rules=list(rules), sources=pins, level=self.level[0], level_set_by=self.level[1], missing=missing,
                flags=flags.flags(result or RESULTS.get(job.get("status"), "UNDETERMINED"), missing, pins,
                                  _dict(job.get("request")).get("as_of")),
                warnings=[row for row in self.warnings if row["request_id"] != request_id])
        return record

    def finished(self, request_id):
        """Keep the open points of a request after its decision, with the later requests that use it."""
        self.warnings = [row for row in self.warnings if row["request_id"] != request_id]
        self.warnings += [dict(request_id=request_id, needed_by=self.dependents(request_id), **row)
                          for row in open_points(self.store.snapshot()["jobs"].get(request_id))]


# ---------------------------------------------------------------- reader of the stored decisions

def _hide(value, private_text, note, mark, path="", ident=None):
    """Copy a value without each text that holds a path or a protected word. `note` receives the field of each one."""
    if isinstance(value, str):
        if not private_text.search(value):
            return value
        note(path, ident)
        return mark
    if isinstance(value, (list, tuple)):
        if all(isinstance(row, str) for row in value):
            if not any(map(private_text.search, value)):
                return list(value)
            note(path, ident)
            return [mark] if mark else None
        return [_hide(row, private_text, note, mark, path, ident) for row in value]
    if not isinstance(value, dict):
        return value
    name = value.get("id")
    ident = name if isinstance(name, str) and not private_text.search(name) else ident
    found = {}
    for key, row in value.items():
        if private_text.search(str(key)):
            note(f"{path}, the name of one field" if path else "the name of one field", ident)
        else:
            found[key] = _hide(row, private_text, note, mark, f"{path}.{key}" if path else str(key), ident)
    return found


def shown(item, text, private_text, command):
    """Protect each printed field of one item and write its text.

    A text with a path or a protected word stays in the journal. The field is None, `missing` names it, and `command`
    gives the stored record to its owner. `text` writes the sentences from the protected item.
    """
    kept = {key: item[key] for key in IDENTITY if key in item}
    rest = {key: value for key, value in item.items() if key not in kept}
    withheld = {}

    def note(field, ident):
        row = _missing(field, f"the text holds a path or a protected word; {command} shows the record", ident)
        withheld[digest(row)] = row

    result = dict(_hide(rest, private_text, note, None), **kept)
    sentences = dict(_hide(rest, private_text, lambda *_: None, WITHHELD), **kept)
    result, sentences = ({key: row[key] for key in item} for row in (result, sentences))
    if withheld:
        for row in (result, sentences):
            row["missing"] = [*(row.get("missing") or []), *withheld.values()]
            # A decision of the system keeps the flags of its recording.
            if item["kind"] != "system-decision":
                row["flags"] = dict(row["flags"], information="INCOMPLETE", missing=[*row["flags"]["missing"], *withheld.values()])
    result["text"] = text(sentences)
    if item.get("intact") is False:
        result["text"] += "\n" + CHANGED
    return result


def option_claims(question):
    """The claims of a question as a reader needs them. A kind outside the known list is None."""
    from .reporting import lineage

    rows = []
    for claim in _rows(question.get("claims")):
        rows.append(dict(id=claim.get("id"), option_id=claim.get("option_id"), criterion_id=claim.get("criterion_id"),
                         side=claim.get("side"), kind=lineage.kind(claim.get("origin")), text=claim.get("text"),
                         **{key: claim[key] for key in CLAIM_FIELDS if claim.get(key) is not None},
                         evidence_id=claim.get("evidence_id"), source=claim.get("source")))
    return rows


def _publication(source):
    source = _dict(source)
    held = _dict(source.get("publication")) or source
    name = [str(held[key]) for key in ("issuer", "author", "title", "edition") if held.get(key)]
    return ", ".join(name) or None


def _claim_text(row):
    value = " ".join(str(row[key]) for key in ("value", "unit") if row.get(key) is not None)
    if row.get("uncertainty") is not None:
        value += f" ± {row['uncertainty']}"
    parts = [f"claim {row['id']}", f"kind {_say(row['kind'])}"]
    if row.get("conditions"):
        parts.append(f"conditions {_say(row['conditions'])}")
    parts.append(f"evidence {_say(row['evidence_id'])}")
    parts.append(f"publication {_say(_publication(row['source']))}")
    return f"{_say(row['text'])}{f', {value}' if value else ''} ({', '.join(parts)})"


def option_item(store, ident, event, state_row):
    """One choice between options with its reasons, its evidence and what opens the question again."""
    record, stored = _dict(event.get("record")), _dict(event.get("result"))
    question, weighed = _dict(record.get("question")), _dict(stored.get("weighing"))
    command, missing = status_command(store, ident), []

    def keep(value, field, affects, ref=None):
        if value in (None, "", [], {}):
            missing.append(_missing(field, affects, ref))
            return None
        return value

    statements = {row.get("id"): row.get("statement") for row in _rows(question.get("options"))}
    chosen = stored.get("option_id", record.get("option_id"))
    claims = option_claims(question)
    states = {**dict.fromkeys(weighed.get("undecided_claims") or [], "undecided"),
              **{row.get("claim_id"): "defeated" for row in _rows(weighed.get("defeated_claims"))}}
    for row in claims:
        for field, affects in (("kind", "the weight of the claim"), ("source", "the way back to the publication"),
                               ("evidence_id", "the way back to the evidence"), ("text", "the meaning of the claim")):
            row[field] = keep(row[field], field, affects, row["id"])
    rejected = []
    for row in _rows(stored.get("rejected")) or [dict(option_id=name) for name in statements if name != chosen]:
        name = row.get("option_id")
        rejected.append(dict(id=name, statement=statements.get(name),
                             reason=keep(row.get("reason"), "reason of the option that was not chosen", "the comparison of the options", name),
                             excluded_by=row.get("excluded_by") or [], dominated_by=row.get("dominated_by")))
    recommendation = _dict(weighed.get("recommendation"))
    policy = record.get("policy", event.get("policy"))
    if policy is None:
        missing.append(_missing("policy", "the owner rules that applied at the time of the choice"))
    current = _dict(state_row)
    item = dict(
        id=ident, kind="option-decision", object=stored.get("object", question.get("object")),
        question=keep(question.get("statement") or question.get("id"), "question", "the meaning of the choice"),
        chosen=dict(id=chosen, statement=keep(statements.get(chosen), "statement", "the meaning of the choice", chosen)),
        reasons=keep(record.get("reasons"), "reasons", "the reuse of the choice"), rejected=rejected,
        conditions=keep(question.get("conditions"), "conditions", "the cases to which the choice applies"),
        **{side: [row for row in claims if row["side"] == side and row["id"] not in states] for side in ("for", "against")},
        undecided=[row for row in claims if states.get(row["id"]) == "undecided"],
        defeated=[row for row in claims if states.get(row["id"]) == "defeated"],
        contradictions=weighed.get("contradictions") or [], different_conditions=weighed.get("different_conditions") or [],
        policy=policy,
        authority=dict(decided_by="owner", actor=event.get("actor"), session=event.get("session"),
                       recorded_at=event.get("time")),
        agrees_with_recommendation=stored.get("agrees_with_recommendation"),
        recommendation=dict(id=recommendation.get("option_id"), reason=recommendation.get("reason")) if recommendation else None,
        reopen=dict(status=current.get("status"), change_condition=recommendation.get("change_condition"),
                    expected_outcome=record.get("expected_outcome"), observations=current.get("outcome_event_ids", [])),
        previous=record.get("previous_decision_id"), reuse=dict(authority="NONE", needs=NEEDS), open=command)
    if item["recommendation"] is None:
        missing.append(_missing("recommendation", "the comparison of the choice with the result of the code"))
    if event.get("time") is None:
        missing.append(_missing("time", "the order of the decisions"))
    if record.get("expected_outcome") is None:
        missing.append(_missing("expected_outcome", "the comparison of the choice with a later observation"))
    missing += [dict(field=row.get("field"), id=row.get("id"), affects=row.get("affects")) for row in _rows(weighed.get("missing"))]
    word = {"met": "PASS", "reopen": "FAIL", "unknown": "INCONCLUSIVE"}.get(current.get("status"), "UNDETERMINED")
    sources = [dict(row["source"], label=row["id"]) for row in claims if isinstance(row["source"], dict)]
    item.update(flags=flags.flags(word, missing, sources, question.get("as_of")))
    item["missing"] = item["flags"]["missing"]
    return item


def option_text(item):
    """The facts of a choice in plain sentences. The text gives information and no instruction."""
    lines = [f"Object: {_say(item['object'])}.", f"Question: {_say(item['question'])}.",
             f"Choice: {_say(item['chosen']['id'])}, {_say(item['chosen']['statement'])}.",
             "Reasons: " + ("; ".join(map(_say, item["reasons"])) if isinstance(item["reasons"], list) else flags.NOT_RECORDED) + "."]
    for row in item["rejected"]:
        code = [f"excluded by {', '.join(map(str, row['excluded_by']))}"] if row["excluded_by"] else []
        code += [f"the code ranks {row['dominated_by']} above it"] if row["dominated_by"] else []
        lines.append(f"Option not chosen: {_say(row['id'])}, {_say(row['statement'])}. Reason: {_say(row['reason'])}"
                     + (f" ({'; '.join(code)})" if code else "") + ".")
    lines.append(f"Conditions: {_say(item['conditions'])}.")
    for name, title in (("for", "Evidence for"), ("against", "Evidence against"), ("undecided", "Evidence without a decision"),
                        ("defeated", "Evidence that the owner withdrew")):
        lines += [f"{title} {_say(row['option_id'])}: {_claim_text(row)}." for row in item[name]]
    lines += [f"Claims that disagree on {row.get('criterion_id')}: {', '.join(map(str, row.get('claim_ids', [])))}."
              for row in _rows(item["contradictions"])]
    recommendation = item["recommendation"]
    lines.append("Recommendation of the code: " + (
        f"{recommendation['id'] or 'none'}. {recommendation['reason']}" if recommendation else flags.NOT_RECORDED + "."))
    lines.append("Owner rules at the time of the choice: " + (
        flags.NOT_RECORDED if item["policy"] is None else "; ".join(
            f"{row.get('id')} on {row.get('field')}, {row.get('rationale')}, owner {_say(row.get('owner'))}"
            for row in _rows(item["policy"])) or "none") + ".")
    lines.append(f"Decided by the {item['authority']['decided_by']}. Previous choice: {item['previous'] or 'none recorded'}.")
    reopen = item["reopen"]
    state = {"reopen": "An observation is outside the expected outcome, and the question is open again",
             "met": "An observation is inside the expected outcome", "open": "The expected outcome has no observation",
             "unknown": "The observation does not decide the expected outcome",
             "recorded": "The choice states no expected outcome"}.get(reopen["status"], "A later choice replaces this one")
    lines.append(f"{state}. What changes the recommendation: "
                 + (_say(reopen["change_condition"]) if not recommendation or recommendation["id"] else
                    "the code gives no recommendation") + ".")
    lines.append(f"Open points: {'; '.join(map(flags.missing_text, item['missing'])) or 'none'}.")
    lines.append("This record grants no permission for a new task.")
    return _join(lines)


def route_object(scope):
    """The object of a route scope. A scope is a record with an object, or a text that names the object."""
    return scope if isinstance(scope, str) else recall_scope(_dict(scope)).get("object")


def route_item(store, state, ident, event):
    """The recorded choice of one route, with the routes that the plan did not choose when the journal holds them."""
    record = _dict(event.get("record"))
    held = _dict(state["decision_routes"].get(digest([record.get("route_id"), record.get("route_revision")])))
    route, missing, command = _dict(held.get("route")), [], status_command(store, ident)
    reasons = record.get("rationale", record.get("reasons"))
    reasons = [reasons] if isinstance(reasons, str) else reasons
    if not reasons:
        missing.append(_missing("reasons", "the reuse of the choice"))
    missing.append(_missing("rejected", "the comparison of the routes; the plan of the case file gives them again"))
    scope = record.get("scope")
    sources = [dict(value, id=name) for name, value in _dict(held.get("evidence")).items() if isinstance(value, dict)]
    result = flags.flags("UNDETERMINED", missing)
    return dict(id=ident, kind="route-decision", object=route_object(scope), question=None,
                chosen=dict(id=record.get("route_id"), statement=route.get("rationale")), reasons=reasons,
                rejected=[], conditions=scope or None, sources=sources, revision=record.get("route_revision"),
                case=held.get("case"), case_digest=held.get("case_digest"), plan_digest=record.get("plan_digest"),
                authority=dict(decided_by="owner", actor=event.get("actor"), session=event.get("session"),
                               recorded_at=event.get("time")),
                stages=[row.get("id") for row in _rows(route.get("stages"))],
                previous=None, reuse=dict(authority="NONE", needs=NEEDS), flags=result, missing=missing, open=command)


def route_text(item):
    return _join([f"Route: {_say(item['chosen']['id'])}, revision {_say(item['revision'])}.",
                  f"Scope: {_say(item['conditions'])}.", f"Reasons of the owner: {_say(item['reasons'])}.",
                  f"Rationale of the route in the plan: {_say(item['chosen']['statement'])}.",
                  f"Stages: {', '.join(map(str, item['stages'])) or flags.NOT_RECORDED}.", "Decided by the owner.",
                  f"Open points: {'; '.join(map(flags.missing_text, item['missing']))}.",
                  "This record grants no permission for a new task."])


def owner_item(store, ident, event, conflict=None):
    """Another decision of the owner: on a conflict, a goal, a rule, a preference, an outcome or a stage."""
    record, missing, command = _dict(event.get("record")), [], status_command(store, ident)
    action = record.get("action", record.get("disposition"))
    rule = _dict(record.get("rule"))
    reason = record.get("reason", record.get("rationale", rule.get("rationale", record.get("owner_instruction_ref"))))
    if reason in (None, ""):
        missing.append(_missing("reasons", "the reuse of the decision"))
    alternatives = [dict(id=row.get("outcome_digest"), sources=[source.get("id") for source in _rows(row.get("sources"))])
                    for row in _rows(_dict(conflict).get("alternatives"))]
    chosen = next((record[key] for key in ("selection", "preference", "decision_event_id", "goal_id", "stage_id")
                   if record.get(key) is not None), _dict(record.get("goal")).get("goal_id") or rule.get("field"))
    found = _dict(event.get("result"))
    held = _dict(found.get("flags"))
    value = held if set(held) >= {"result", "information", "missing", "validity"} else flags.flags("UNDETERMINED", missing)
    return dict(id=ident, kind="conflict-decision" if record.get("conflict_id") else "owner-decision", action=action,
                object=_dict(conflict).get("object"), question=None, chosen=dict(id=chosen, statement=None),
                reasons=None if reason is None else [reason], rejected=[row for row in alternatives if row["id"] != chosen and chosen
                                                                        not in row["sources"]],
                conflict_id=record.get("conflict_id"),
                authority=dict(decided_by="owner", actor=event.get("actor"), session=event.get("session"),
                               recorded_at=event.get("time")),
                comparison=dict(result=found["result"], reason=found.get("reason")) if found.get("result") else None,
                rule={key: rule[key] for key in RULE_FIELDS if key in rule} or None,
                previous=record.get("previous_decision_id"), reuse=dict(authority="NONE", needs=NEEDS), flags=value,
                missing=[*missing, *(row for row in value["missing"] if row not in missing)], open=command)


def owner_text(item):
    lines = [f"Decision of the owner: {_say(item['action'])}. Subject: {_say(item['chosen']['id'])}.",
             f"Reasons: {'; '.join(map(_say, item['reasons'] or [None]))}."]
    if rule := item["rule"]:
        scope = [f"{key} {_say(rule[key])}" for key in RULE_FIELDS[2:] if rule.get(key) not in (None, [], {})]
        lines.append(f"Owner of the rule: {_say(rule.get('owner'))}. The rule applies to: {', '.join(scope)}.")
    if found := item["comparison"]:
        lines.append(f"Result of the comparison: {found['result']}, {_say(found['reason'])}. {flags.sentence(item['flags'])}")
    lines.append(f"Open points: {'; '.join(map(flags.missing_text, item['missing'])) or 'none'}.")
    return _join(lines)


def system_item(record):
    """One decision of the system as it was recorded, and the comparison of the record with its digest."""
    return dict(record, kind="system-decision", intact=record_is_intact(record))


def system_text(record):
    level = _dict(record.get("level_set_by"))
    lines = [f"Decision of the system: {_say(record.get('action'))}. "
             f"Request: {record.get('request_id') or 'the whole goal ' + _say(record.get('goal_id'))}. "
             f"Choice: {_say(record.get('choice'))}.", f"Reason: {_say(record.get('reason'))}.",
             f"Level of freedom: {_say(record.get('level'))}, set by the "
             + (f"user with {_say(level.get('reference'))}" if level.get("by") == "user" else _say(level.get("by"))) + "."]
    lines += [f"Other possibility: {_say(row.get('id'))}. Reason: {_say(row.get('reason'))}." for row in _rows(record.get("alternatives"))]
    if isinstance(record.get("flags"), dict):
        lines.append(flags.sentence(record["flags"]))
    lines += [warning_text(row) for row in _rows(record.get("warnings"))]
    return _join(lines)


def warning_text(row):
    needed = row.get("needed_by")
    use = ("the recorded route does not tell which later request uses it" if needed is None else
           f"later requests that use it: {', '.join(needed)}" if needed else "no later request of the goal uses it")
    return f"Open point of the earlier request {row.get('request_id')}: {flags.missing_text(row)}; {use}."


def own_event(store, event):
    """A choice between options belongs to its actor in each session. Another decision belongs to its session too."""
    record = event["record"]
    return event.get("actor") == store.actor and (
        record.get("action") in ("select_option", "outcome") or event.get("session") == store.session)


def prompt_decision(store, state, row, private_text):
    """Offer one original reason only with an intact matching event. Its chain keeps all alternatives and evidence."""
    ref = row["reference"]
    ident = ref["id"]
    event = _dict(state["decision_events"].get(ident))
    record = _dict(event.get("record"))
    if not record or not own_event(store, event):
        return {}
    pointer = dict(open=status_command(store, ident), authority="NONE")
    if row["eligibility"] == "STALE":
        return pointer
    if event.get("fingerprint") != digest(record) or ref["digest"] != digest(event):
        row.update(eligibility="UNKNOWN", reason="decision digest missing or changed")
        return pointer
    reasons = record.get("reasons") or record.get("rationale")
    if isinstance(reasons, str):
        reasons = [reasons]
    if isinstance(reasons, list) and len(reasons) == 1:
        reason = reasons[0]
        if isinstance(reason, str) and reason.isprintable() and reason.strip() and not private_text.search(reason):
            # A fragment can reverse the meaning of an exception. Keep the full reason or the pointer.
            return dict(pointer, owner_reason=reason)
    return pointer


def event_item(store, state, ident, event, current, private_text, **fields):
    """One decision of the owner for a reader. `intact` compares the record with the digest of its recording."""
    record = event["record"]
    if record.get("action") == "select_option":
        item, text = option_item(store, ident, event, current.get(ident)), option_text
    elif record.get("disposition") == "choose":
        item, text = route_item(store, state, ident, event), route_text
    else:
        item, text = owner_item(store, ident, event, state["conflict_events"].get(record.get("conflict_id"))), owner_text
    item["intact"] = event.get("fingerprint") == digest(record) if event.get("fingerprint") else None
    return shown(dict(item, **fields), text, private_text, status_command(store, ident, "record"))


def _current(state, actor, diagnostics=None):
    from .decisions import choice_states

    return {row["event_id"]: row for row in choice_states(state["decision_events"], actor, diagnostics)}


def object_decisions(store, state, asked, private_text):
    """The current option choice, route choices and conflict choices of the asked objects.

    `asked` gives the match of each object. The best match comes first, and the newest one inside one rank.
    """
    current, rows, diagnostics = _current(state, store.actor), [], []
    replaced = set()
    for ident, event in state["decision_events"].items():
        try:
            record = event["record"]
            if not own_event(store, event):
                continue
            if record.get("previous_decision_id") and record.get("conflict_id"):
                replaced.add(record["previous_decision_id"])
            if record.get("action") == "select_option":
                name = current[ident]["object"] if ident in current else None
            elif record.get("disposition") == "choose":
                name = route_object(record.get("scope"))
            elif record.get("action") in ("select", "correct", "limit", "require_decision"):
                name = _dict(state["conflict_events"].get(record.get("conflict_id"))).get("object")
            else:
                continue
            if isinstance(name, str) and name in asked:
                match = asked[name]
                rows.append((match["rank"], -(event.get("sequence") or 0), ident, event_item(
                    store, state, ident, event, current, private_text, match={key: match[key] for key in ("reason", "terms")})))
        except (AttributeError, KeyError, TypeError, ValueError):
            diagnostics.append(f"malformed decision record {ident}")
    return [row[3] for row in sorted(rows, key=lambda row: row[:3]) if row[2] not in replaced], diagnostics


# ---------------------------------------------------------------- chain from a report to each source

def claim_changes(before, after):
    """The claims that are new, absent or different between a choice and its previous one."""
    old, new = ({row["id"]: row for row in option_claims(_dict(_dict(event.get("record")).get("question")))}
                for event in (before, after))
    changed = []
    for ident in [*old, *(name for name in new if name not in old)]:
        if ident not in new:
            changed.append(dict(claim=ident, change="absent"))
        elif ident not in old:
            changed.append(dict(claim=ident, change="new"))
        elif fields := [key for key in {**old[ident], **new[ident]} if old[ident].get(key) != new[ident].get(key)]:
            changed.append(dict(claim=ident, change="different", fields=sorted(fields)))
    return changed


def _owned(store, kind, row):
    if kind == "decision":
        return own_event(store, row)
    return (row.get("session") == store.session and row.get("project", store.key) == store.key
            and row.get("actor", store.actor) == store.actor)


def _owned_records(store, state, ident):
    """The journal by kind, and the records of this project, user and session that one ID names."""
    maps = {kind: state.get(name, {}) for kind, name in (
        ("request", "jobs"), ("decision", "decision_events"), ("conflict", "conflict_events"),
        ("goal", "decision_goals"), ("record", "decision_records"))}
    start = [(kind, ident) for kind, rows in maps.items() if ident in rows]
    require(start, "prepared job unavailable")
    start = [(kind, name) for kind, name in start if _owned(store, kind, maps[kind][name])]
    require(start, "different session, project or state owner")
    return maps, start


def stored_records(store, state, ident):
    """The stored records of one ID with each text, for their owner. No text is withheld and nothing is added to them."""
    maps, start = _owned_records(store, state, ident)
    return dict(status="FOUND", id=ident, records=[dict(kind=kind, record=maps[kind][name]) for kind, name in start])


def chain(store, state, ident, private_text):
    """Follow each decision that one ID rests on, oldest first, and each source that these decisions use.

    `ident` names a request, a decision, a conflict or a goal. The reply lists each record. It cuts nothing.
    """
    maps, start = _owned_records(store, state, ident)
    state = {**{name: {} for name in ("jobs", *STAGE_JOURNAL)}, **state}
    jobs, events, conflicts, goals, records = maps.values()
    current, gaps, missing = _current(state, store.actor), [], []

    def owned(kind, row):
        return _owned(store, kind, row)

    seen, queue, sources = {}, list(start), {}

    def follow(kind, name, link):
        if name in (None, "") or (kind, name) in seen:
            return
        row = maps[kind].get(name)
        if row is None:
            missing.append(_missing(f"{kind} {name}", f"the chain after {link}"))
        elif owned(kind, row):
            queue.append((kind, name))
        else:
            missing.append(_missing(f"{kind} {name}", f"the chain after {link}; the record belongs to another session"))

    def use(row, user):
        key = digest(row)
        sources.setdefault(key, dict(row, used_by=[]))
        if user not in sources[key]["used_by"]:
            sources[key]["used_by"].append(user)

    while queue:
        kind, name = queue.pop(0)
        if (kind, name) in seen:
            continue
        row = maps[kind][name]
        seen[kind, name] = row
        try:
            if kind == "request":
                for source in job_sources(row):
                    use({key: source.get(key) for key in ("pin", "publication", "locator", "revision")}, name)
                ref = _dict(row.get("stage_ref"))
                follow("decision", ref.get("authorization_event_id"), name)
                for key, event in events.items():
                    record = _dict(event.get("record"))
                    if (ref and record.get("disposition") == "choose" and record.get("route_id") == ref.get("route_id")
                            and record.get("route_revision") == ref.get("route_revision")):
                        follow("decision", key, name)
                for prior in (_dict(row.get("reuse")).get("id"),
                              _dict(_dict(row.get("calculation_record")).get("reused_from")).get("request_id")):
                    follow("request", prior, name)
                for key, value in conflicts.items():
                    if value.get("request_id") == name and owned("conflict", value):
                        follow("conflict", key, name)
                for key, value in goals.items():
                    if owned("goal", value) and any(item.get("request_id") == name for item in value.get("request_refs", [])):
                        follow("goal", key, name)
                about = recall_scope(_dict(_dict(row.get("request")).get("conditions"))).get("object")
                for key, value in current.items():
                    if about is not None and value["object"] == about:
                        follow("decision", key, name)
            elif kind == "goal":
                follow("decision", row.get("owner_decision_event"), name) if row.get("owner_decision_event") else missing.append(
                    _missing("owner decision of the goal", "the authority of the goal", name))
                for item in row.get("request_refs", []):
                    follow("request", item.get("request_id"), name)
            elif kind == "conflict":
                for key, event in events.items():
                    if _dict(event.get("record")).get("conflict_id") == name and own_event(store, event):
                        follow("decision", key, name)
                for alternative in _rows(row.get("alternatives")):
                    for source in _rows(alternative.get("sources")):
                        if source.get("id") in jobs:
                            follow("request", source["id"], name)
            elif kind == "decision":
                record = row["record"]
                follow("decision", record.get("previous_decision_id"), name)
                follow("decision", record.get("decision_event_id"), name)
                follow("conflict", record.get("conflict_id"), name)
                for outcome in _dict(current.get(name)).get("outcome_event_ids", []):
                    follow("decision", outcome, name)
                if record.get("action") == "select_option":
                    for claim in option_claims(_dict(record.get("question"))):
                        source = _dict(claim["source"])
                        use(dict(claim=claim["id"], evidence_id=claim["evidence_id"], publication=_publication(source),
                                 locator=source.get("locator"), revision=source.get("revision", source.get("edition"))), name)
                    for rule in _rows(record.get("policy", row.get("policy"))):
                        follow("decision", rule.get("event_id"), name)
                if record.get("action") == "outcome":
                    use(dict(claim=None, evidence_id=record.get("evidence_id"), publication=None, locator=None, revision=None), name)
            else:
                follow("request", row.get("request_id"), name) if row.get("request_id") in jobs else None
                follow("goal", row.get("goal_id"), name)
                for rule in _rows(row.get("rules")):
                    follow("decision", rule.get("event_id"), name)
                for source in _rows(row.get("sources")):
                    use({key: source.get(key) for key in ("pin", "publication", "locator", "revision")}, name)
            if kind in ("request", "goal"):
                field = "request_id" if kind == "request" else "goal_id"
                for key, value in records.items():
                    if value.get(field) == name and owned("record", value):
                        queue.append(("record", key))
        except (AttributeError, KeyError, TypeError) as error:
            gaps.append(f"malformed {kind} record {name}: {type(error).__name__}")

    found = []
    for (kind, name), row in seen.items():
        try:
            if kind == "record":
                item = shown(system_item(row), system_text, private_text, status_command(store, name, "record"))
            elif kind == "decision":
                before = events.get(_dict(row["record"]).get("previous_decision_id"))
                item = event_item(store, state, name, row, current, private_text, **(
                    dict(changes=claim_changes(before, row)) if before and row["record"].get("action") == "select_option" else {}))
            else:
                continue
            found.append((row.get("time") is None, row.get("time") or 0, row.get("sequence") or 0, name, item))
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            gaps.append(f"malformed {kind} record {name}: {type(error).__name__}")
    decisions = [row[4] for row in sorted(found, key=lambda row: row[:4])]
    if any(kind in ("request", "goal") for kind, _ in seen) and not any(kind == "record" for kind, _ in seen):
        missing.append(_missing("decisions of the system", NO_RECORD))
    rows = list(sources.values())
    missing += [_missing("publication", "the way back to the original source",
                         row.get("claim") or row.get("evidence_id") or _dict(row.get("pin")).get("id"))
                for row in rows if not row["publication"]]
    withheld = []

    def protect(row, mark, note):
        command = status_command(store, row["used_by"][0], "record")
        return dict(_hide({key: value for key, value in row.items() if key != "used_by"}, private_text, lambda field, ident: note.append(
            _missing(f"{field} of a source", f"the text holds a path or a protected word; {command} shows the record", ident)), mark),
            used_by=row["used_by"])

    printed, rows = [protect(row, WITHHELD, []) for row in rows], [protect(row, None, withheld) for row in rows]
    missing = _hide(missing, private_text, lambda *_: None, WITHHELD) + withheld
    lines = [f"Chain of {ident}. Decisions: {len(decisions)}. Sources: {len(rows)}."]
    lines += [f"{number}. {item['text']}" for number, item in enumerate(decisions, 1)]
    lines += [f"Source: {_say(_publication(dict(publication=row['publication'])) if isinstance(row['publication'], dict) else row['publication'])}, "
              f"locator {_say(row['locator'])}, revision {_say(row['revision'])}, used by {', '.join(row['used_by'])}." for row in printed]
    lines += [f"Missing: {flags.missing_text(row)}." for row in missing]
    return dict(status="FOUND" if decisions else "EMPTY", id=ident, kinds=[kind for kind, _ in start],
                requests=[name for kind, name in seen if kind == "request"], goals=[name for kind, name in seen if kind == "goal"],
                conflicts=[name for kind, name in seen if kind == "conflict"], total=len(decisions), decisions=decisions,
                sources=rows, missing=missing, diagnostics=gaps, text=_join(lines))


def summary(store, state, ident, private_text):
    """The number of decisions behind one request, the command that shows them, and the open warnings."""
    held = chain(store, state, ident, private_text)
    latest = {}
    for item in held["decisions"]:
        if item["kind"] == "system-decision":
            for row in _rows(item.get("warnings")):
                latest[digest([row.get(key) for key in ("request_id", "field", "id")])] = row
    # The open points of the requests themselves now decide. A warning of a solved point stays in its record only.
    points = [dict(request_id=name, needed_by=next((row.get("needed_by") for row in latest.values()
                                                    if row["request_id"] == name), None), **row)
              for name in held["requests"] for row in _hide(
                  open_points(state["jobs"].get(name)), private_text, lambda *_: None, WITHHELD)]
    return dict(total=held["total"], command=status_command(store, ident), warnings=points)


_CONTINUATION_COLLECTIONS = {
    "working-state": ("jobs",),
    "case-memory": ("jobs", "decision_records"),
    "reported-work": ("reported_work",),
    "failure": ("jobs", "reported_work"),
    "stage-result": ("stage_results",),
    "procedure": ("stages",),
    "procedure-revision": ("stages",),
    "decision": ("decision_records", "decision_events"),
    "decision-route": ("decision_routes",),
    "option-decision": ("decision_events",),
    "conflict": ("conflict_events",),
    "decision-rule": ("decision_rules",),
}


def continuation_scope(payload, *, tasks=(), requirements=()):
    """Keep the identities and typed authority scope of the exact delivered interpretation."""
    goals = [row for row in payload.get("goal_routes", ()) if type(row) is dict]
    if isinstance(payload.get("goal_id"), str):
        goals.append(payload)
    refs = {(collection, row["goal_id"]) for row in goals if isinstance(row.get("goal_id"), str)
            for collection in ("decision_goals",)}
    effects = {}
    for row in tasks:
        ident = row.get("request_id") if type(row) is dict else None
        if isinstance(ident, str):
            refs.add(("jobs", ident))
            if row.get("dependent_effect", True):
                effects[ident] = bool(effects.get(ident) or row.get("refused"))
    artifacts = {}
    for key in ("goal_evidence", "recall"):
        for item in payload.get(key, ()):
            if type(item) is not dict:
                continue
            ref = item.get("reference", {})
            if type(ref) is dict and isinstance(ref.get("id"), str):
                refs.update((collection, ref["id"]) for collection in _CONTINUATION_COLLECTIONS.get(ref.get("kind"), ()))
            named_tasks = [item.get("task"), *item.get("tasks", ())]
            refs.update(("jobs", ident) for ident in named_tasks if isinstance(ident, str))
            if isinstance(item.get("artifact"), str) and isinstance(item.get("artifact_digest"), str):
                artifacts[item["artifact"]] = item["artifact_digest"]
    sections = [{key: item[key] for key in ("skill_id", "section", "sha256")}
                for item in payload.get("skill_references", ()) if type(item) is dict
                and all(isinstance(item.get(key), str) for key in ("skill_id", "section", "sha256"))]
    return dict(records=sorted(refs), effects=effects, requirements=list(requirements), artifacts=artifacts, sections=sections)


def continuation_revisions(store, state, scope, *, verify_sources):
    """Return current owned revisions for named inputs and applicable late owner rules."""
    from .policy import rule_applicability

    def owned(row, *, shared=False):
        return (type(row) is dict and row.get("project", store.key) == store.key
                and row.get("actor", store.actor) == store.actor
                and (shared or row.get("session", store.session) == store.session))

    records = []
    for collection, ident in scope["records"]:
        row = state.get(collection, {}).get(ident)
        if collection == "decision_rules" and isinstance(row, list):
            row = [item for item in row if owned(item, shared=True)]
        elif not owned(row, shared=collection in {"stages", "decision_events"}):
            row = None
        method = None
        if collection == "jobs" and isinstance(row, dict):
            operation = row.get("operation")
            if isinstance(operation, str):
                method = state.get("active", {}).get(operation)
            if ident in scope["effects"]:
                # Claim and progress may follow resolution. Input and authority still need the same revision.
                fields = ("request", "operation", "input_digest", "stage_ref", "revision", "policy_revision", "cancel_requested")
                row = {field: row.get(field) for field in fields}
        records.append([collection, ident, digest(row), method])
    rules = []
    now = time.time()
    for revision_list in state.get("decision_rules", {}).values():
        for row in revision_list:
            if not owned(row, shared=True) or not row.get("active"):
                continue
            rule = row.get("rule")
            if type(rule) is dict and any(
                rule_applicability(rule, dict(project=store.key, domain=scope.get("domain"),
                    operation=scope.get("operation"), purpose=scope.get("purpose")),
                    scope.get("conditions", {}), now=now) is not None
                for scope in scope["requirements"]
            ):
                rules.append(digest(row))
    artifacts = scope["artifacts"]
    sections = scope["sections"]
    if verify_sources and (artifacts or sections):
        from . import operations

        for name, sha256 in artifacts.items():
            require(digest(operations.project_file(store, name).read_bytes()) == sha256,
                    "continuation artifact revision changed")
        if sections:
            package = operations.package
            manifest = package.manifest()
            for item in sections:
                package.resolve_section(manifest, item["skill_id"], item["section"], item["sha256"])
    return records, sorted(rules)
