"""Plan bounded evidence questions and review attributed local source returns."""

from datetime import date

from . import flags
from .state import digest, require, text
from .experiments import _pin

QUESTIONS = {
    "software": (
        "Which requests, decisions and state changes produce this behavior?",
        "Which recorded decision and constraints explain this choice?",
        "Which symbol, package, deployment and revision contain it?",
        "Which callers, consumers, data and tests interact with it?",
    ),
    "mechanical": (
        "Which geometry, tolerances and operating conditions govern drive and load motion and fit at the interface?",
        "Which design, friction and maintenance evidence explains the behavior?",
        "Which assembly, interface, occurrence and reference frame locate it?",
        "Which drives, loads, guards and service interfaces interact with the part? Which surfaces restrain it, and what clearance and path does assembly require?",
    ),
    "electrical": (
        "Which paths carry current, and which protection operates in each stated condition?",
        "Which protection objective and requirement explain this choice?",
        "Which circuit, terminal and installation revision contain it?",
        "Which upstream protection and downstream equipment interact with it?",
    ),
    "building": (
        "Which elements carry the stated load or flow through the works?",
        "Which design basis, site conditions and alterations explain it?",
        "Which site, level, element and drawing revision locate it?",
        "Which neighboring works and services interact with the supports? Which visible supports and ground interfaces carry loads, and which subsurface conditions lack separate evidence?",
    ),
}
DUTIES = ("mechanism", "reason", "location", "interaction")
CAUSES = ("measurement", "instrument", "configuration", "integration", "calculation", "model",
          "missing_procedure", "wrong_use", "environment", "unsupported_inference", "unknown")
FIELDS = {"discipline", "subject", "baseline", "conditions", "duties", "reason_kind",
          "constraints", "criteria", "contrary", "preferred_solution", "reviewer", "research", "diagnosis"}
REASONS = {
    "purpose": "Which intended function or requirement does this serve?",
    "physical_mechanism": "Which physical or computational mechanism produces this result under the stated conditions?",
    "history": "Which recorded decision and evidence explain why this choice was made?",
}


def _questions(specification):
    discipline = specification["discipline"]
    table = QUESTIONS.get("building" if discipline == "civil" else discipline)
    require(table is not None, "unknown investigation discipline")
    duties = specification["duties"]
    require(type(duties) is list and duties and len(duties) == len(set(duties))
            and set(duties) <= {*DUTIES, "change"}, "invalid investigation duty")
    words = dict(zip(DUTIES, table))
    reason = specification.get("reason_kind")
    require(reason is None or "reason" in duties and reason in REASONS, "invalid investigation reason kind")
    if reason:
        words["reason"] = REASONS[reason]
    words["change"] = "Which check would demonstrate the proposed effect and preserve an unaffected function?"
    return [dict(id=duty, question=words[duty], status="OPEN") for duty in duties]


def _diagnosis(specification):
    row = specification.get("diagnosis")
    if row is None:
        return None
    require(type(row) is dict and row.keys() == {"failure", "unaffected_function", "hypotheses"},
            "diagnosis needs failure, an independent unaffected function and competing explanations")
    for field in ("failure", "unaffected_function"):
        text(row[field])
    hypotheses = row["hypotheses"]
    require(type(hypotheses) is list and hypotheses, "diagnosis needs an explanation")
    seen = set()
    for entry in hypotheses:
        require(type(entry) is dict and entry.keys() == {"id", "kind", "statement", "for", "against", "prediction"}
                and entry["kind"] in CAUSES, "invalid competing explanation")
        ident = text(entry["id"], strict=True)
        require(ident not in seen, "duplicate explanation")
        seen.add(ident)
        text(entry["statement"])
        for side in ("for", "against"):
            require(type(entry[side]) is list and all(map(_pin, entry[side])), "diagnosis evidence needs exact pins")
    unknown = [entry["id"] for entry in hypotheses if entry["prediction"] is None]
    return dict(row, distinction_open=bool(unknown) or len({digest(entry["prediction"]) for entry in hypotheses}) < 2,
                without_prediction=unknown, retains_other_causes=True)


def _assertion(ident, claims, independence, rejection_answers):
    from .decisions import _sources

    origins, repeated = {}, {}
    for side in ("for", "against"):
        lineage = _sources([dict(id=row["id"], evidence_id=row["source"]["pin"]["id"],
                                 source=row["source"], origin="source") for row in claims if row["side"] == side])
        origins[side] = lineage["independent_sources"]
        repeated[side] = lineage["repeated"]
    if origins["for"] and origins["against"]:
        status = "CONFLICT"
    elif origins["for"] >= independence:
        status = "SUPPORTED"
    elif rejection_answers and origins["against"] >= independence:
        status = "REJECTED"
    else:
        status = "OPEN"
    return dict(id=ident, status=status, conflict=status == "CONFLICT",
                independent_origins=origins["against" if status == "REJECTED" else "for"],
                independent_origins_by_side=origins, repeated_evidence=repeated)


def _rejection_answers(research, duties):
    requested = research.get("rejection_answers", [])
    require(type(requested) is list, "rejection answers must name duties and assertions")
    pairs = set()
    for row in requested:
        require(type(row) is dict and row.keys() == {"duty", "assertion"}
                and isinstance(row["duty"], str) and row["duty"] in duties,
                "rejection answer must name a current duty and exact assertion")
        pair = row["duty"], text(row["assertion"], strict=True)
        require(pair not in pairs, "duplicate rejection answer")
        pairs.add(pair)
    return requested


def _read_claim_source(store, row):
    """Match an explicitly named local source and its quoted passage under current access."""
    from . import policy, project_graph
    from .operations import project_file

    source = row["source"]
    pin = source["pin"]
    name = source.get("path", pin["id"])
    try:
        effective = policy.resolve(store, store.snapshot())
        path = project_graph.relative(name)
        require(effective["harness"] and "local" in effective["locations"] and not project_graph._protected(path.parts),
                "local investigation source unavailable")
        if path.parts[0] in project_graph.PRIVATE_SOURCE_ROOTS:
            scope, _, _ = project_graph.owner_scope(store)
            require(project_graph.visible(scope, name), "private source outside access scope")
        raw = project_file(store, name).read_bytes()
    except (OSError, RuntimeError, TypeError, ValueError):
        return None, "exact local source is unavailable under current scope"
    if digest(raw) != pin["digest"]:
        return None, "exact local source digest differs"
    locator = source["locator"]
    if isinstance(locator, dict):
        if locator.keys() != {"start_byte", "end_byte"}:
            return None, "exact source byte range is unavailable"
        start, end = locator["start_byte"], locator["end_byte"]
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
            return None, "exact source byte range is outside the source"
        raw = raw[start:end]
    elif locator != "whole source":
        return None, "exact source byte range is unavailable"
    try:
        passage = raw.decode("utf-8")
    except UnicodeError:
        return None, "exact source passage is not UTF-8"
    if passage != row["claim"]:
        return None, "exact passage does not match the reported wording"
    return dict(path=name, sha256=pin["digest"], locator=locator, result="EXACT"), None


def _research(specification, questions, *, store=None):
    research = specification.get("research")
    if research is None:
        return None
    fields = {"decision", "permitted_origins", "quality_criteria", "max_reads",
              "required_independent_origins", "returns"}
    require(type(research) is dict and fields <= research.keys() <= fields | {"stop_observation", "rejection_answers"},
            "invalid bounded research declaration")
    text(research["decision"])
    origins = research["permitted_origins"]
    quality = research["quality_criteria"]
    require(type(origins) is list and origins and all(type(value) is str and value for value in origins)
            and len(origins) == len(set(origins)) and type(quality) is list and quality
            and all(type(value) is str and value.strip() for value in quality), "research needs permitted origins and quality criteria")
    budget, independence = research["max_reads"], research["required_independent_origins"]
    require(type(budget) is int and budget > 0 and type(independence) is int and independence > 0,
            "research needs a read budget and independence threshold")
    returns = research["returns"]
    require(type(returns) is list and len(returns) <= budget, "research request exceeds its read budget")
    stop = research.get("stop_observation")
    if stop is not None:
        require(type(stop) is dict and stop.keys() == {"kind", "scope_digest", "source"}
                and stop["kind"] == "no_new_leads" and _pin(stop["source"])
                and stop["scope_digest"] == digest([research["decision"], origins, specification["conditions"]]),
                "research stop observation has different evidence scope")
    accepted, gaps, reported = [], [], []
    seen = set()
    used_origins = set()
    duties = {row["id"] for row in questions}
    rejection_answers = _rejection_answers(research, duties)
    for row in returns:
        require(type(row) is dict and row.keys() == {"id", "duty", "origin_id", "claim", "assertion", "side", "source",
                                                       "applicability", "quality_checked"},
                "invalid research return")
        key = text(row["id"], strict=True)
        text(row["claim"])
        text(row["assertion"], strict=True)
        require(key not in seen and row["duty"] in duties and row["side"] in ("for", "against"),
                "duplicate research return or unknown duty")
        seen.add(key)
        source = row["source"]
        if row["origin_id"] not in origins:
            gaps.append(dict(id=key, duty=row["duty"], reason="source origin is outside the permitted scope"))
            continue
        used_origins.add(row["origin_id"])
        try:
            date.fromisoformat(source["date"])
            dated = True
        except (ValueError, KeyError, TypeError):
            dated = False
        if (type(source) is not dict or not all(source.get(field) for field in
                ("document_id", "edition", "locator")) or not dated or not _pin(source.get("pin"))
                or row["applicability"] != specification["conditions"] or row["quality_checked"] != quality):
            gaps.append(dict(id=key, duty=row["duty"], reason="source pin, quality or applicable conditions are missing"))
            continue
        if store is not None:
            checked, reason = _read_claim_source(store, row)
            if checked is None:
                reported.append(dict(row, verification="REPORTED"))
                gaps.append(dict(id=key, duty=row["duty"], reason=reason))
                continue
            row = dict(row, verification="SOURCE_TEXT_MATCHED", evidence=checked,
                       source=dict(source, sha256=checked["sha256"]))
        accepted.append(row)
    for question in questions:
        duty = question["id"]
        rows = [row for row in accepted if row["duty"] == duty]
        permitted_rejections = {row["assertion"] for row in rejection_answers if row["duty"] == duty}
        groups = {row["assertion"]: [] for row in rejection_answers if row["duty"] == duty}
        for row in rows:
            groups.setdefault(row["assertion"], []).append(row)
        basis = [_assertion(ident, claims, independence, ident in permitted_rejections)
                 for ident, claims in groups.items()]
        question["assertions"] = basis
        question["independent_origins"] = min((item["independent_origins"] for item in basis), default=0)
        question["research_claims"] = [row["id"] for row in rows]
        states = {item["status"] for item in basis}
        if "CONFLICT" in states:
            question["status"] = "CONFLICT"
        elif states and "OPEN" not in states and not any(gap["duty"] == duty for gap in gaps):
            question["status"] = states.pop() if len(states) == 1 else "RESOLVED"
    open_questions = [row["id"] for row in questions if row["status"] in {"OPEN", "CONFLICT"}]
    reason = ("sufficient" if not open_questions else "budget_exhausted" if len(returns) == budget
              else "no_new_leads" if stop and store is None else "scope_exhausted"
              if used_origins == set(origins) and not stop else "open")
    return dict(decision=research["decision"], claims=accepted, open_questions=open_questions, gaps=gaps,
                read_count=len(returns), max_reads=budget, stop_condition=reason,
                assessment_scope=("exact local source text and caller-reported applicability and methods"
                                  if store is not None else "supplied local source records"),
                **({"reported_claims": reported, "method_verification": "UNESTABLISHED"} if store is not None else {}),
                **({"stop_observation": stop} if stop and store is None else
                   {"reported_stop_observation": stop} if stop else {}))


def prepare(specification, *, store=None):
    """Build the neutral investigator packet without sending the preferred solution."""
    require(type(specification) is dict and specification.keys() <= FIELDS
            and {"discipline", "subject", "baseline", "conditions", "duties", "reviewer"} <= specification.keys(),
            "invalid investigation declaration")
    text(specification["subject"])
    require(_pin(specification["baseline"]) and type(specification["conditions"]) is dict
            and specification["conditions"], "investigation needs an exact baseline and conditions")
    reviewer = specification["reviewer"]
    require(type(reviewer) is dict and reviewer.keys() == {"id", "previously_exposed"}
            and (reviewer["previously_exposed"] is None or type(reviewer["previously_exposed"]) is bool),
            "investigation reviewer must state prior exposure")
    text(reviewer["id"])
    questions = _questions(specification)
    research = _research(specification, questions, store=store)
    diagnosis = _diagnosis(specification)
    packet = {field: specification[field] for field in ("discipline", "subject", "baseline", "conditions",
                                                         "constraints", "criteria", "contrary")
              if field in specification}
    open_questions = [row for row in questions if row["status"] == "OPEN"]
    result = ("CONFLICT" if any(row["status"] == "CONFLICT" for row in questions) else
              "UNKNOWN" if open_questions else "PASS")
    sources = [row["source"] for row in research["claims"]] if research else []
    return dict(packet=dict(packet, questions=questions), reviewer=reviewer, research=research,
                diagnosis=diagnosis, independent_review="UNESTABLISHED",
                flags=flags.flags(result, [{"field": row["id"], "affects": "investigation conclusion"}
                                           for row in open_questions], sources))
