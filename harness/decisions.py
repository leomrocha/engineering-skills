"""Weigh options, select a test that separates causes, and build report delivery records.

weigh and next_test are pure functions. They give a recommendation with its reasons and counter reasons. They never
decide: each result states final_decision "owner". Claims that disagree stay in the result.
"""
from itertools import product
import json
import math
import re

from . import flags

# An option leads only when its advantage in the score between 0 and 1 is larger. A question can state its own margin.
MARGIN = 0.05
MAX_WEIGHTED_GOALS = 8


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _keyed(rows, name):
    _check(type(rows) is list and all(type(row) is dict and isinstance(row.get("id"), str) and row["id"] for row in rows),
           f"{name}: expected a list of records with an id")
    result = {row["id"]: row for row in rows}
    _check(len(result) == len(rows), f"{name}: duplicate id")
    return result


def _states(claims):
    """The state of each claim from the attacks: accepted, defeated or undecided (grounded semantics).

    An attack defeats a claim only when the owner confirmed it (confirmed_by "owner" on the attacking claim). Another
    attack of an accepted claim leaves its target undecided, so a proposed attack removes no evidence.
    """
    attackers = {ident: {other for other, row in claims.items() if ident in row.get("attacks", [])} for ident in claims}
    state = {}
    while True:
        new = {ident for ident in claims if ident not in state
               and all(state.get(other) == "defeated" for other in attackers[ident])}
        if not new:
            return {ident: state.get(ident, "undecided") for ident in claims}, attackers
        state.update(dict.fromkeys(new, "accepted"))
        for ident in new:
            for target in claims[ident].get("attacks", []):
                if claims[ident].get("confirmed_by") == "owner":
                    state[target] = "defeated"
                else:
                    state.setdefault(target, "undecided")


BASIS = ("conditions", "scope", "datum")


def _basis(row):
    """The conditions, the scope and the datum that a claim states."""
    return {key: row[key] for key in BASIS if row.get(key) not in (None, "", [], {})}


def _by_basis(rows):
    """Group claims by the stated basis. Claims without a basis form one group."""
    groups = {}
    for row in rows:
        groups.setdefault(json.dumps(_basis(row), sort_keys=True, ensure_ascii=False, default=str), []).append(row)
    return list(groups.values())


def _names(items, last="and"):
    items = list(dict.fromkeys(map(str, items)))
    return ", ".join(items[:-1]) + f" {last} " + items[-1] if len(items) > 1 else "".join(items)


def _missing(field, ident, affects):
    return dict(field=field, id=ident, affects=affects)


def _different_basis(option, criterion, rows, missing):
    """The values of one option and criterion that differ and that stand on different stated bases.

    A claim that states no basis beside one that does enters the list of missing items."""
    if any(map(_basis, rows)):
        missing += [_missing("conditions", row["id"], f"the comparison of the claims {_names(r['id'] for r in rows)}")
                    for row in rows if not _basis(row)]
    return dict(option_id=option, criterion_id=criterion, claim_ids=[row["id"] for row in rows],
                values=[dict(claim_id=row["id"], value=row.get("value"), unit=row.get("unit"), side=row["side"],
                             basis=_basis(row) or None, evidence_id=row.get("evidence_id")) for row in rows])


def _scores(options, goals, claims, state):
    """Score ranges between 0 and 1, the contradictions, the values on different bases, the absent evidence and inputs.

    A score is the ratio to the best value. Two sources with two values give a range that holds both. An absent value
    gives the range 0 to 1. Without a direction, options with different values get this range too: it holds both readings.
    """
    from .reporting import in_base_unit, values_agree

    scores, contradictions, different, unknown, missing = {}, [], [], [], []
    for goal in goals:
        ident, ranges, dimensions = goal["id"], {}, set()
        for option in options:
            rows = [row for row in claims.values() if row["option_id"] == option and row.get("criterion_id") == ident
                    and row.get("value") is not None and state[row["id"]] != "defeated"]
            if not rows:
                unknown.append(dict(option_id=option, criterion_id=ident))
                continue
            bounds = {}
            for row in rows:
                value = row["value"] if isinstance(row["value"], list) else [row["value"]] * 2
                _check(len(value) == 2 and all(type(v) in (int, float) and math.isfinite(v) for v in value)
                       and value[0] <= value[1], f"claim {row['id']}: expected a number or a range [low, high]")
                converted = [in_base_unit(v, row.get("unit"), row.get("uncertainty") or 0) for v in value]
                dimensions.add(converted[0][0])
                bounds[row["id"]] = (converted[0][1] - converted[0][2], converted[1][1] + converted[1][2])
                if not isinstance(row["value"], list) and row.get("uncertainty") is None:
                    missing.append(_missing("uncertainty", row["id"], f"the range of {option} on {ident}"))
            ranges[option] = (min(low for low, _ in bounds.values()), max(high for _, high in bounds.values()))

            def differ(members):
                pairs = [bounds[row["id"]] for row in members]
                return (max(low for low, _ in pairs)
                        > min(high for _, high in pairs) + 1e-9 * max(map(abs, ranges[option])))

            groups = _by_basis(rows)
            for members in filter(differ, groups):
                contradictions.append(dict(option_id=option, criterion_id=ident, claim_ids=[row["id"] for row in members],
                                           values=[row["value"] for row in members],
                                           evidence_ids=[row.get("evidence_id") for row in members],
                                           **({"basis": _basis(members[0])} if _basis(members[0]) else {})))
            if len(groups) > 1 and differ(rows):
                different.append(_different_basis(option, ident, rows, missing))
        _check(len(dimensions) < 2, f"criterion {ident}: the claims use units that do not convert")
        lower = goal.get("direction") == "lower"
        ends = [end for pair in ranges.values() for end in pair]
        least, most = (min(ends), max(ends)) if ends else (0, 0)

        def score(value):
            if least < 0 or lower and least == 0:  # no ratio exists: use the position in the range
                place = (value - least) / (most - least) if most > least else 1
                return 1 - place if lower else place
            if lower:
                return least / value if value > least else 1
            return value / most if most else 1

        directed = goal.get("direction") in ("higher", "lower")
        if not directed:
            missing.append(_missing("direction", ident, f"the ranking of the options on {ident}"))
        for option in options:
            pair = [score(end) for end in ranges[option]] if option in ranges and (directed or least == most) else [0, 1]
            scores[option, ident] = (min(pair), max(pair))
    return scores, contradictions, different, unknown, missing


def _weightings(goals):
    """The corners of the permitted weights. Without a weight, each goal alone is a corner: each weighting is possible.

    A goal without a weight beside goals with a weight has no upper end: its corners are the weight 0 and this goal alone."""
    alone = [[float(i == j) for j in range(len(goals))] for i in range(len(goals))]
    weighted = [goal.get("weight") is not None for goal in goals]
    if not any(weighted):
        return alone
    _check(sum(weighted) <= MAX_WEIGHTED_GOALS, f"at most {MAX_WEIGHTED_GOALS} goals can have weights")
    ranges = []
    for goal, stated in zip(goals, weighted):
        weight = goal["weight"] if stated else [0, 0]
        weight = weight if isinstance(weight, list) else [weight, weight]
        _check(len(weight) == 2 and all(type(w) in (int, float) for w in weight) and 0 <= weight[0] <= weight[1] < math.inf,
               f"criterion {goal['id']}: expected a weight or a range [low, high]")
        ranges.append(weight)
    corners = [[w / sum(corner) for w in corner] for corner in product(*ranges) if sum(corner) > 0]
    corners += [corner for corner, stated in zip(alone, weighted) if not stated]
    _check(corners, "one weight must be above zero")
    return corners


def _dominated(options, goals, scores, margin):
    """The options that another option equals or exceeds for each permitted weighting, with that other option.

    One weighting must give an advantage above the margin. A loss of each size keeps the option open."""
    if not goals:
        return {}
    corners = _weightings(goals)

    def total(option, weights, end):
        return sum(w * scores[option, goal["id"]][end] for w, goal in zip(weights, goals))

    result = {}
    for option in options:
        for other in options:
            if other == option or result.get(other) == option:
                continue
            gaps = [total(other, corner, 0) - total(option, corner, 1) for corner in corners]
            if min(gaps) >= -1e-9 and max(gaps) > margin:
                result[option] = other
                break
    return result if len(result) < len(options) else {}


def _prediction_evidence(question, tests, protocols):
    """Read only matching finalized comparisons from the owning experiment journal."""
    results, gaps = {}, []
    for row in question.get("observations", ()):
        _check(type(row) is dict and row.get("test_id") in tests, "observation names an unknown test")
        if row.get("origin") != "assumption":
            gaps.append(dict(test_id=row["test_id"], evidence_id=row.get("evidence_id"),
                             reason="supplied observation is not an authorized experiment reading"))
    for test_id, test in tests.items():
        pin = test.get("protocol")
        if pin is None:
            continue
        row = (protocols or {}).get(test_id)
        if row is None:
            gaps.append(dict(test_id=test_id, reason="exact experiment protocol unavailable"))
            continue
        protocol = row["protocol"]
        if (pin != {"id": protocol["id"], "revision": protocol["revision"], "digest": row["protocol_digest"]}
                or protocol["question_id"] != question.get("id") or protocol["test_id"] != test_id
                or protocol["predictions"] != test.get("predictions", {})):
            gaps.append(dict(test_id=test_id, reason="test, predictions or question differ from the frozen protocol"))
            continue
        review = row["review"]
        if row["stop"] is not None or review is None or review["result"] in ("UNKNOWN", "INCONCLUSIVE"):
            gaps.append(dict(test_id=test_id, reason="comparison stopped or lacks an eligible review"))
            continue
        results[test_id] = [item["finding"] for item in row["observations"]
                            if item["status"] == "ADMITTED" and item["finding"] in ("PASS", "FAIL")]
    return results, gaps


def _excluded_causes(options, tests, results):
    """Apply one unambiguous admitted result. Disagreement keeps the causes open."""
    excluded, conflicts = {}, []
    for test_id, seen in results.items():
        if not seen or any(value != seen[0] for value in seen):
            if seen:
                conflicts.append(dict(test_id=test_id, values=seen))
            continue
        if seen[0] not in ("PASS", "FAIL"):
            continue
        for option, prediction in tests[test_id].get("predictions", {}).items():
            if option != "other" and option in options and prediction != seen[0]:
                excluded.setdefault(option, []).append(test_id)
    return excluded, conflicts


def _sources(rows):
    """The kinds of the claims, and the count of the originals behind the claims that are a source of a fact.

    independent_sources counts an original publication once for each of its editions and copies. repeated lists the
    evidence IDs with one original. lineage_unknown lists the evidence IDs whose claims name no publication.
    kind_unknown lists the claims whose origin is no known kind: each of them counts as a source."""
    from .reporting import lineage

    kinds, facts, kind_unknown = {}, [], []
    for row in rows:
        origin = row.get("origin")
        known = lineage.kind(origin)
        written = origin.strip() if isinstance(origin, str) else "" if origin is None else json.dumps(origin, ensure_ascii=False)
        name = known or written or "unstated"
        if written and not known:
            kind_unknown.append(row["id"])
        kinds.setdefault(name, []).append(row["id"])
        if name not in lineage.NO_SOURCE:
            facts.append(row)
    first = {}
    links = [(first.setdefault(row["evidence_id"], index), index, "same evidence_id") for index, row in enumerate(facts)]
    groups = lineage.originals([row.get("source") for row in facts], [link for link in links if link[0] != link[1]])
    repeated = []
    for group in groups:
        idents = list(dict.fromkeys(facts[index]["evidence_id"] for index in group["members"]))
        if len(idents) > 1:
            repeated.append(dict(evidence_ids=idents, uncertain=group["uncertain"],
                                 reasons=[reason for reason in group["reasons"] if reason != "same evidence_id"]))
    named = {row["evidence_id"] for row in facts if lineage.states_identity(row.get("source"))}
    return dict(independent_sources=len(groups), kinds=kinds, repeated=repeated,
                lineage_unknown=[ident for ident in first if ident not in named], kind_unknown=kind_unknown)


def _owner_set(row):
    return row.get("set_by") == "owner"


def _without_proposals(question):
    """The question without each weight and grade that the owner did not set, or None when it holds none."""
    criteria = [dict(id=row) if isinstance(row, str) else row for row in question.get("criteria", [])]
    claims = question.get("claims", [])
    if not any("weight" in row and not _owner_set(row) for row in criteria) and not any(
            "grade" in row and not _owner_set(row) for row in claims):
        return None
    drop = lambda row, name: {k: v for k, v in row.items() if k != name or _owner_set(row)}  # noqa: E731
    return dict(question, criteria=[drop(row, "weight") for row in criteria], claims=[drop(row, "grade") for row in claims])


def weigh(question, *, protocols=None):
    """Weigh the options of one question, and add the effect of each contradiction and of each proposed weight.

    conflict_effect gives the recommendation for each side of each contradiction between values.
    without_proposals gives the recommendation without the weights and grades that lack set_by "owner".
    different_conditions holds values that stand on different stated conditions: they are no contradiction.
    missing lists each absent input as field, id and the part of the result that it affects.
    """
    result = _weigh(question, protocols=protocols)
    claims = {row["id"]: row for row in question.get("claims", [])}
    effects = []
    for row in result["contradictions"]:
        if "criterion_id" not in row or "values" not in row:
            continue
        sides = []
        for ident in row["claim_ids"]:
            others = set(row["claim_ids"]) - {ident}
            kept = [dict(c, attacks=[a for a in c.get("attacks", []) if a not in others])
                    for c in claims.values() if c["id"] not in others]
            sides.append(dict(claim_id=ident, value=claims[ident]["value"],
                              option_id=_weigh(dict(question, claims=kept), protocols=protocols)["recommendation"]["option_id"]))
        effects.append(dict(option_id=row["option_id"], criterion_id=row["criterion_id"], sides=sides,
                            changes_recommendation=len({side["option_id"] for side in sides}) > 1))
    result["conflict_effect"] = effects
    reduced = _without_proposals(question)
    if reduced is not None:
        other = _weigh(reduced, protocols=protocols)
        result["without_proposals"] = dict(option_id=other["recommendation"]["option_id"], close_options=other["close_options"])
        if other["recommendation"]["option_id"] != result["recommendation"]["option_id"]:
            result["recommendation"]["reason"] += " This result depends on weights or grades that the owner did not set."
    return result


def _weigh(question, *, protocols=None):
    """Weigh the options of one question and return a recommendation with its reasons, or the open options.

    question holds options (id, statement) and optionally question_type ("design", "value" or "cause"), criteria,
    claims, tests and observations.
    criteria: a string, or id, kind ("goal" or "constraint"), direction ("higher" or "lower") and weight [low, high].
    A criterion without a kind ranks as a goal, and a claim against it leaves its option undecided. A criterion without a
    direction ranks no option.
    claims: id, option_id, side ("for" or "against"), text, evidence_id, and optionally criterion_id, value with unit
    and uncertainty, conditions, scope, datum, grade (1 is the strongest) with grade_basis, attacks (the claim IDs that it refutes), origin (the
    kind of the statement, kb/lineage.py) and source (title, issuer or author, edition, revision, locator, document_id,
    sha256, derived_from). A source in another form, such as a text, stays in the claim and names no publication.
    observations: supplied readings remain visible without granting prediction evidence.
    Only reviewed, protocol-bound owner-journal observations may exclude a cause.
    An accepted claim against a constraint excludes the option. A disputed constraint gives no recommendation for the
    option. Only an observation excludes a cause, and a cause question always keeps the option "other".
    """
    _check(type(question) is dict, "expected a question object")
    kind = question.get("question_type")
    _check(kind in (None, "design", "value", "cause"), "unknown question_type")
    options = _keyed(question.get("options"), "options")
    _check(options, "a question needs an option")
    if kind == "cause":
        options.setdefault("other", dict(id="other", statement="A cause that this list does not name"))
    criteria = _keyed([dict(id=row) if isinstance(row, str) else row for row in question.get("criteria", [])], "criteria")
    claims = _keyed(question.get("claims", []), "claims")
    tests = _keyed(question.get("tests", []), "tests")
    for ident, row in claims.items():
        _check(row.get("option_id") in options, f"claim {ident}: unknown option")
        _check(row.get("side") in ("for", "against"), f"claim {ident}: side is for or against")
        _check(row.get("criterion_id") is None or row["criterion_id"] in criteria, f"claim {ident}: unknown criterion")
        _check(set(row.get("attacks", [])) <= claims.keys(), f"claim {ident}: attacks an unknown claim")
        _check(row.get("evidence_id"), f"claim {ident}: evidence_id is absent")
        _check("grade" not in row or type(row["grade"]) is int and row["grade"] > 0 and row.get("grade_basis"),
               f"claim {ident}: a grade is a positive integer with a grade_basis")
    margin = question.get("margin", MARGIN)
    _check(type(margin) in (int, float) and 0 <= margin < 1, "margin is a number from 0 to below 1")
    state, attackers = _states(claims)
    # A kind outside the two known ones is no statement of the kind.
    unstated = [row["id"] for row in criteria.values() if row.get("kind") not in ("goal", "constraint")]
    goals = [row for row in criteria.values() if row.get("kind") != "constraint"]
    prediction_evidence, observation_gaps = _prediction_evidence(question, tests, protocols)
    excluded, contradictions = _excluded_causes(options, tests, prediction_evidence)
    disputed, reasons_open, different, unproven, missing, attacked = {}, {}, [], [], [], False
    if kind is None:
        missing.append(_missing("question_type", question.get("id"), "the rule that selects between open options"))
    for ident in unstated:
        against = [c for c in claims.values() if c.get("criterion_id") == ident and c["side"] == "against"
                   and state[c["id"]] != "defeated"]
        missing.append(_missing("kind", ident, "the exclusion of " + _names(c["option_id"] for c in against) if against else
                                f"the use of {ident} as a goal or as a constraint"))
        for option in options if kind != "cause" else ():
            if found := [c["id"] for c in against if c["option_id"] == option]:
                reasons_open.setdefault(option, []).append(
                    f"The criterion {ident} states no kind. As a constraint it excludes {option} (claim {_names(found)}).")
    for row in criteria.values():
        if row.get("kind") != "constraint" or kind == "cause":
            continue
        for option in options:
            stated = [c for c in claims.values() if c["option_id"] == option and c.get("criterion_id") == row["id"]]
            sides = {side: [c["id"] for c in stated if c["side"] == side and state[c["id"]] == "accepted"]
                     for side in ("for", "against")}
            unsettled = [c["id"] for c in stated if c["side"] == "against" and state[c["id"]] == "undecided"]
            attacked = attacked or bool(unsettled)
            if unsettled or sides["for"] and sides["against"]:
                disputed[option] = unsettled + sides["against"]
            if sides["for"] and sides["against"]:
                accepted = [c for c in stated if state[c["id"]] == "accepted"]
                groups = _by_basis(accepted)
                for members in groups:
                    if {c["side"] for c in members} == {"for", "against"}:
                        contradictions.append(dict(
                            option_id=option, criterion_id=row["id"],
                            claim_ids=[c["id"] for side in ("for", "against") for c in members if c["side"] == side],
                            **({"basis": _basis(members[0])} if _basis(members[0]) else {})))
                if len(groups) > 1:
                    different.append(_different_basis(option, row["id"], accepted, missing))
            elif sides["against"]:
                excluded.setdefault(option, []).extend(sides["against"])
            elif all(state[c["id"]] == "defeated" for c in stated):
                unproven.append(dict(option_id=option, criterion_id=row["id"]))
    viable = [option for option in options if option not in excluded]
    scores, differing, bases, unknown, absent_inputs = _scores(viable, goals, claims, state)
    contradictions += differing
    different += bases
    missing += absent_inputs
    unknown += [row for row in unproven if row["option_id"] in viable]
    if any(goal.get("weight") is not None for goal in goals):
        missing += [_missing("weight", goal["id"], "the range of the permitted weights") for goal in goals
                    if goal.get("weight") is None]
    beaten = _dominated(viable, goals, scores, margin)
    close = [option for option in viable if option not in beaten]
    support = []
    for option in viable:
        rows = [c for c in claims.values() if c["option_id"] == option and c["side"] == "for" and state[c["id"]] != "defeated"]
        support.append(dict(option_id=option, best_grade=min((c["grade"] for c in rows if "grade" in c), default=None),
                            **_sources(rows)))
    selected, reason = None, None
    named = [option for option in close if option != "other"] if kind == "cause" else close
    if kind == "value" and len(close) > 1:
        graded = [row for row in support if row["option_id"] in close and row["best_grade"]]
        best = [row for row in graded if row["best_grade"] == min(r["best_grade"] for r in graded)]
        if len(best) == 1:
            selected = best[0]["option_id"]
            reason = f"{selected} has the strongest evidence grade ({best[0]['best_grade']}). The other values stay possible."
    elif kind == "cause":
        confirmed = {test_id for test_id, seen in prediction_evidence.items()
                     if len(named) == 1 and seen and seen[0] in ("PASS", "FAIL")
                     and all(value == seen[0] for value in seen)
                     and tests[test_id].get("predictions", {}).get(named[0]) == seen[0]}
        if len(named) == 1 and (confirmed or next(r for r in support if r["option_id"] == named[0])["independent_sources"]):
            selected = named[0]
            reason = f"{selected} is the one named cause that the evidence supports and does not contradict. Another cause stays possible."
    elif len(close) == 1:
        selected = close[0]
        if len(viable) == 1 and len(options) > 1:
            reason = f"{selected} is the one option that no constraint excludes."
        elif len(viable) == 1:
            reason = f"{selected} is the one option of the question. No comparison exists."
        else:
            weighted = any(goal.get("weight") is not None for goal in goals)
            reason = (f"{selected} equals or exceeds each other option "
                      + ("in the full range of the weights." if weighted else "on each criterion."))
    if selected in disputed or selected in reasons_open:
        selected = None
    if selected:
        open_constraints = [row["criterion_id"] for row in unproven if row["option_id"] == selected]
        if open_constraints:
            reason += (f" No claim states that {selected} meets the constraint{'s' if len(open_constraints) > 1 else ''} "
                       f"{_names(open_constraints)}.")
        silent = [row["id"] for row in missing if row["field"] == "uncertainty"]
        if silent and len(viable) > 1 and (beaten or kind == "value"):
            reason += (f" {'The claims' if len(silent) > 1 else 'The claim'} {_names(silent)} state{'' if len(silent) > 1 else 's'} "
                       "no uncertainty. The comparison uses the stated values.")
        for row in missing:
            if row["field"] in ("direction", "weight") or row["field"] == "kind" and viable != [selected]:
                reason += f" The criterion {row['id']} states no {row['field']}."
    # A criterion on which another open or beaten option has a higher score is a reason against the selected option.
    # A criterion without a direction has a leader only when it ranks no option above another one.
    directed = [goal for goal in goals if goal.get("direction") in ("higher", "lower")]
    leaders = {goal["id"]: max(viable, key=lambda o: sum(scores[o, goal["id"]])) for goal in directed if viable}
    better = [dict(criterion_id=goal["id"], better_option=leaders[goal["id"]]) for goal in directed
              if selected and scores[leaders[goal["id"]], goal["id"]][0] > scores[selected, goal["id"]][1] + 1e-9]
    needs, none_left = [], []
    if not viable:
        # Each option has its own exclusion. The facts name the constraint or the test, and the claims.
        none_left = [dict(option_id=option, criterion_ids=list(dict.fromkeys(
            claims[ident]["criterion_id"] for ident in excluded[option] if ident in claims)),
            claim_ids=[ident for ident in excluded[option] if ident in claims],
            test_ids=[ident for ident in excluded[option] if ident in tests and ident not in claims]) for option in options]
        reason = "No option stays open. " + " ".join(
            f"{row['option_id']}: " + "; ".join(filter(None, (
                f"the constraint{'s' if len(row['criterion_ids']) > 1 else ''} {_names(row['criterion_ids'])} "
                f"exclude{'' if len(row['criterion_ids']) > 1 else 's'} it (claim {_names(row['claim_ids'])})"
                if row["claim_ids"] else "",
                f"the observed result of {_names(row['test_ids'])} excludes it" if row["test_ids"] else ""))) + "."
            for row in none_left)
        if contradictions:
            needs.append("a decision on the claims that disagree")
    elif selected is None:
        absent = sorted({row["criterion_id"] for row in unknown if row["option_id"] in close})
        if absent:
            needs.append("evidence on " + ", ".join(absent))
        if undirected := [row["id"] for row in missing if row["field"] == "direction"]:
            needs.append("the direction of " + ", ".join(undirected))
        if unclear := [ident for ident in unstated if any(c.get("criterion_id") == ident and c["option_id"] in reasons_open
                                                          for c in claims.values() if c["side"] == "against")]:
            needs.append("the kind of " + ", ".join(unclear))
        if contradictions or attacked:
            needs.append("a decision on the claims that disagree")
        if different:
            needs.append("the conditions that apply to " + _names(row["criterion_id"] for row in different))
        if kind == "cause":
            needs.append("a test that separates the open causes")
        elif kind != "value" and len(set(leaders.values())) > 1 and not any(goal.get("weight") is not None for goal in goals):
            needs.append("the weight of " + ", ".join(leaders))
        elif unweighted := [row["id"] for row in missing if row["field"] == "weight"]:
            needs.append("the weight of " + ", ".join(unweighted))
        names = ", ".join(f"{option} ({', '.join(disputed[option])})" for option in close if option in disputed)
        reason = ("".join(f"{text} " for option in close for text in reasons_open.get(option, ())) +
                  (f"A constraint of {names} is disputed. " if names else
                   f"The evidence does not separate {', '.join(close)}. " if len(close) > 1 else "") +
                  f"The decision needs {' and '.join(needs) or 'a further criterion'}.")
    conditions = [f"the weight of {row['criterion_id']} increases ({row['better_option']} is better on it)" for row in better]
    conditions += [f"evidence on {row['criterion_id']} for {row['option_id']} appears" for row in unknown]
    conditions += [f"claim {ident}, now defeated, holds" for ident in claims
                   if state[ident] == "defeated" and claims[ident].get("criterion_id")]
    conditions += [f"claim {ident} is refuted" for option in excluded for ident in excluded[option] if ident in claims]
    mine = [row for row in claims.values() if row["option_id"] == selected and state[row["id"]] != "defeated"]
    return dict(
        question_type=kind,
        recommendation=dict(
            option_id=selected, reason=reason,
            **{"for": [row["id"] for row in mine if row["side"] == "for"]},
            against=[dict(claim_id=row["id"], criterion_id=row.get("criterion_id")) for row in mine if row["side"] == "against"] + better,
            change_condition=("; ".join(conditions) or "A new claim or criterion appears.") if selected else None),
        close_options=close,
        excluded=[dict(option_id=option, excluded_by=reasons) for option, reasons in excluded.items()],
        dominated=[dict(option_id=option, by=other) for option, other in beaten.items()],
        scores=[dict(option_id=option, criterion_id=goal, range=list(pair)) for (option, goal), pair in scores.items()],
        support=support, contradictions=contradictions, different_conditions=different, unknown=unknown, needs=needs,
        no_option_left=none_left, missing=missing,
        undecided_claims=[ident for ident in claims if state[ident] == "undecided"],
        defeated_claims=[dict(claim_id=ident, defeated_by=sorted(a for a in attackers[ident] if state[a] == "accepted"))
                         for ident in claims if state[ident] == "defeated"],
        **({"observation_gaps": observation_gaps} if observation_gaps else {}),
        assumed_observations=[row["test_id"] for row in question.get("observations", []) if row.get("origin") == "assumption"],
        margin=margin, final_decision="owner")


def next_test(question, *, protocols=None):
    """Return the test whose predictions separate the most pairs of open causes. Risk and then cost break a tie.

    A test holds id, predictions (option ID to expected result), and optionally risk and cost as numbers. A value breaks
    a tie only between two tests that state it. When an absent value leaves the tie, test_id is None, equal_tests names
    the tests and missing names the values. A cause without a prediction is not separated. A closed protocol does not authorize another exposure.
    """
    tests = _keyed(question.get("tests", []), "tests")
    open_causes = [option for option in weigh(dict(question, question_type="cause"), protocols=protocols)["close_options"]
                   if option != "other"]
    observed, gaps = _prediction_evidence(question, tests, protocols)
    closed = {ident for ident, row in (protocols or {}).items() if row["stop"] is not None or row["review"] is not None
              or not row.get("latest", True) or row["exposure"] is not None}
    exclusions = {"protocol_gaps": gaps, "closed_tests": sorted(closed)} if gaps or closed else {}
    ranked = []
    for ident, test in tests.items():
        predictions = test.get("predictions", {})
        known = [option for option in open_causes if option in predictions]
        pairs = [[a, b] for i, a in enumerate(known) for b in known[i + 1:] if predictions[a] != predictions[b]]
        if pairs and ident not in observed and ident not in closed:
            ranked.append((-len(pairs), ident, pairs, [option for option in open_causes if option not in predictions]))
    if not ranked:
        return dict(test_id=None, separates=[], without_prediction=open_causes, other_tests=[], equal_tests=[], missing=[],
                    reason="No available test separates the open causes.", final_decision="owner", **exclusions)

    def before(first, other):
        """True when a stated risk, or else a stated cost, puts the first test before the other one."""
        for name in ("risk", "cost"):
            pair = [tests[ident].get(name) for ident in (first, other)]
            if None not in pair and pair[0] != pair[1]:
                return pair[0] < pair[1]
        return False

    most = -min(row[0] for row in ranked)
    front = sorted(row[1] for row in ranked if -row[0] == most)
    unbeaten = [ident for ident in front if not any(before(other, ident) for other in front)] or front
    absent = [_missing(name, ident, f"the order of {_names(front)}") for ident in front for name in ("risk", "cost")
              if len(front) > 1 and tests[ident].get(name) is None]
    tied = len(unbeaten) > 1 and any(row["id"] in unbeaten for row in absent)
    rows = {row[1]: row for row in ranked}
    counts = f"{most} of {len(open_causes) * (len(open_causes) - 1) // 2} pairs of open causes"
    rest = " ".join(f"{ident} states no {_names([row['field'] for row in absent if row['id'] == ident], 'and no')}."
                    for ident in dict.fromkeys(row["id"] for row in absent))
    if tied:
        return dict(test_id=None, separates=[], without_prediction=[
            option for option in open_causes if any(option in rows[ident][3] for ident in unbeaten)], equal_tests=unbeaten, missing=absent,
                    other_tests=sorted((ident for ident in rows if ident not in unbeaten), key=lambda ident: (rows[ident][0], ident)),
                    reason=f"{_names(unbeaten)} each separate {counts}. {rest} The stated values give no order between them.",
                    final_decision="owner", **exclusions)
    best = rows[unbeaten[0]]

    def order(ident):
        risk, cost = tests[ident].get("risk"), tests[ident].get("cost")
        return rows[ident][0], risk is None, risk or 0, cost is None, cost or 0, ident

    return dict(test_id=best[1], separates=best[2], without_prediction=best[3], equal_tests=[], missing=absent,
                other_tests=sorted((ident for ident in rows if ident != best[1]), key=order),
                reason=f"{best[1]} separates {counts}." + (f" {rest}" if rest else ""),
                exposure_authority="owner protocol authorization required",
                final_decision="owner", **exclusions)


DIRECTIONS = ("at_least", "at_most", "equal")


def answer(question, *, protocols=None):
    """Weigh one question. A cause question with tests also returns the next test."""
    result = dict(question=question, weighing=weigh(question, protocols=protocols))
    if question.get("question_type") == "cause" and question.get("tests"):
        result["next_test"] = next_test(question, protocols=protocols)
    return result


def _measure(row, name):
    _check(type(row) is dict and type(row.get("value")) in (int, float) and math.isfinite(row["value"])
           and isinstance(row.get("unit"), str) and row["unit"], f"{name}: expected a finite value and a unit")
    uncertainty = row["uncertainty"] if row.get("uncertainty") is not None else 0
    _check(type(uncertainty) in (int, float) and 0 <= uncertainty < math.inf, f"{name}: invalid uncertainty")
    return row


def record_choice(record):
    """Check the owner's choice and return the state of the question at the time of the choice.

    The owner can choose each option, also an excluded one. The result states the difference from the recommendation.
    """
    question = record.get("question")
    weighed = weigh(question)
    _check(isinstance(question.get("id"), str) and question["id"], "the question needs an id")
    options = {row["id"]: row for row in question["options"]}
    chosen = record.get("option_id")
    _check(chosen in options, "option_id names no option of the question")
    reasons = record.get("reasons")
    _check(type(reasons) is list and reasons and all(isinstance(row, str) and row.strip() for row in reasons),
           "a choice needs at least one reason")
    stated = record.get("rejected", {})
    _check(type(stated) is dict and set(stated) <= options.keys() - {chosen}, "rejected names an unknown or the chosen option")
    excluded = {row["option_id"]: row["excluded_by"] for row in weighed["excluded"]}
    beaten = {row["option_id"]: row["by"] for row in weighed["dominated"]}
    expected = record.get("expected_outcome")
    if expected is not None:
        _measure(expected, "expected_outcome")
        _check(expected.get("direction") in DIRECTIONS and isinstance(expected.get("quantity"), str) and expected["quantity"],
               "expected_outcome needs a quantity and the direction at_least, at_most or equal")
    recommended = weighed["recommendation"]["option_id"]
    route = options[chosen].get("route_id")
    return dict(
        next_action=(dict(kind="choose_route", route_id=route,
                          detail="Record the disposition choose for this route. Each stage needs its own authorization.")
                     if route else
                     dict(kind="plan_route", intended_result=options[chosen].get("statement", chosen),
                          detail="Request a route from eng_sk plan. The reasons and the expected outcome of this choice apply.")),
        question_id=question["id"], object=question.get("object"), option_id=chosen, weighing=weighed,
        agrees_with_recommendation=None if recommended is None else recommended == chosen,
        rejected=[dict(option_id=ident, reason=stated.get(ident), excluded_by=excluded.get(ident, []),
                       dominated_by=beaten.get(ident)) for ident in options if ident != chosen])


def choice_preview(record):
    """The lines that the owner reads before the confirmation of a choice."""
    result = record_choice(record)
    weighed = result["weighing"]
    recommended = weighed["recommendation"]
    lines = [f"Question: {result['question_id']}", f"Choice: {result['option_id']}",
             "Reasons: " + "; ".join(record["reasons"]),
             f"Recommendation: {recommended['option_id'] or 'none'}. {recommended['reason']}"]
    lines += [f"Not chosen: {row['option_id']}. {row['reason'] or 'No reason stated.'}" for row in result["rejected"]]
    lines += [f"Claims that disagree on {row.get('criterion_id', row.get('test_id'))}: {', '.join(map(str, row.get('values', row.get('claim_ids', []))))}"
              for row in weighed["contradictions"]]
    lines += [f"Values on different conditions for {row['criterion_id']}: " + "; ".join(map(_stated_value, row["values"]))
              for row in weighed["different_conditions"]]
    unread = flags.unread_date(record["question"].get("as_of"))
    lines += [f"Missing: {flags.missing_text(row)}" for row in [*weighed["missing"], *([unread] if unread else [])]]
    return lines


def _stated_value(row):
    """One value of different_conditions as text, with the basis that its claim states."""
    value = row["side"] if row["value"] is None else " ".join(str(part) for part in (row["value"], row["unit"]) if part is not None)
    basis = ", ".join(f"{key} {part}" for key, part in (row["basis"] or {}).items())
    return f"{value} (claim {row['claim_id']}, {basis or 'no stated conditions'})"


def compare_outcome(expected, record):
    """Compare a later observation with the expected outcome: met, not_met or unknown.

    unknown means that the uncertainty of the observation reaches over the limit, or that the units do not convert.
    missing names each absent uncertainty: the comparison then uses the stated values. flags holds the three flags.
    """
    from .reporting import in_base_unit

    _check(isinstance(record.get("evidence_id"), str) and record["evidence_id"], "an outcome needs an evidence_id")
    observed = _measure(record.get("observed"), "observed")

    def reply(result, reason, word, reopen=False, missing=()):
        absent = [row["id"] for row in missing if row["field"] == "uncertainty"]
        if absent:
            reason += f". No uncertainty is stated for {_names(absent)}. The comparison uses the stated values"
        return dict(result=result, reason=reason, reopen=reopen, missing=list(missing),
                    flags=flags.flags(word, missing, [row for row in (expected, observed) if row], record.get("as_of")))

    if expected is None:
        return reply("unknown", "the decision states no expected outcome", "UNKNOWN",
                     missing=[_missing("expected_outcome", None, "the comparison of the observation")])
    for key in ("quantity", "datum", "scope", "conditions"):
        if expected.get(key) != observed.get(key) or (key == "quantity" and not expected.get(key)):
            return reply("unknown", f"the {key} differs or is missing", "UNKNOWN", missing=[
                _missing(key, name, "the comparison of the observation")
                for name, row in (("expected_outcome", expected), ("observed", observed)) if row.get(key) in (None, "")])
    want, limit, tolerance = in_base_unit(expected["value"], expected["unit"], expected.get("uncertainty") or 0)
    have, value, spread = in_base_unit(observed["value"], observed["unit"], observed.get("uncertainty") or 0)
    if want != have:
        return reply("unknown", "the units do not convert", "UNKNOWN", missing=[
            _missing("a unit that converts", "observed", "the comparison of the observation")])
    missing = [_missing("uncertainty", name, "the result of the comparison")
               for name, row in (("expected_outcome", expected), ("observed", observed)) if row.get("uncertainty") is None]
    tolerance += max(math.ulp(float(limit)), math.ulp(float(value)))
    low, high = value - spread, value + spread
    inside = {"at_least": (limit - tolerance, math.inf), "at_most": (-math.inf, limit + tolerance),
              "equal": (limit - tolerance, limit + tolerance)}[expected["direction"]]
    if inside[0] <= low and high <= inside[1]:
        return reply("met", "the observation is inside the expected range", "PASS", missing=missing)
    if high < inside[0] or low > inside[1]:
        return reply("not_met", "the observation is outside the expected range", "FAIL", True, missing)
    return reply("unknown", "the uncertainty of the observation reaches over the limit", "INCONCLUSIVE", missing=missing)


def choice_key(event):
    """The object and the question ID of a stored choice. A second object can use the same question ID."""
    result, question = event.get("result") or {}, event["record"].get("question") or {}
    return result.get("object", question.get("object")), result.get("question_id", question.get("id"))


def choice_states(events, actor, diagnostics=None):
    """The current choice of each question of each object of one actor, with its outcomes.

    status is open (an expected outcome waits for an observation), recorded, met, unknown or reopen. An event that no
    reader can use gives one line in `diagnostics`, and the other events stay readable. An absent field is None.
    """
    rows, current, outcomes = [], {}, {}
    for ident, event in events.items():
        try:
            if event.get("actor") == actor and event["record"].get("action") in ("select_option", "outcome"):
                rows.append((event["sequence"], ident, event, json.dumps(choice_key(event), default=str)))
        except (AttributeError, KeyError, TypeError):
            if diagnostics is not None:
                diagnostics.append(f"malformed decision record {ident}")
    rows.sort(key=lambda row: (type(row[0]) is not int, row[0] if type(row[0]) is int else 0, row[1]))
    for _, ident, event, key in rows:
        if event["record"]["action"] == "select_option":
            current[key] = ident, event
        else:
            outcomes.setdefault(event["record"].get("decision_event_id"), []).append((ident, event))
    result = []
    for ident, event in current.values():
        stored, record = event.get("result") or {}, event["record"]
        seen = outcomes.get(ident, [])
        found = [row.get("result") or {} for _, row in seen]
        if seen:
            status = "reopen" if any(row.get("reopen") for row in found) else found[-1].get("result", "unknown")
        else:
            status = "open" if record.get("expected_outcome") else "recorded"
        name, question_id = choice_key(event)
        result.append(dict(question_id=question_id, object=name, option_id=stored.get("option_id", record.get("option_id")),
                           event_id=ident, status=status,
                           agrees_with_recommendation=stored.get("agrees_with_recommendation"),
                           outcome_event_ids=[row for row, _ in seen]))
    return result


def _pinned(source):
    if not isinstance(source, dict) or not isinstance(source.get("locator"), str) or not source["locator"].strip():
        return False
    revision = source.get("revision")
    hashes = [source[k] for k in ("digest", "sha256") if source.get(k) is not None]
    if any(not isinstance(value, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", value) for value in hashes):
        return False
    return bool(hashes or type(revision) is int or isinstance(revision, str) and revision.strip())


def _same_value(actual, expected):
    """Keep Boolean and numeric values distinct, including nested frame data."""
    from .state import encode
    try:
        return encode(actual) == encode(expected)
    except (TypeError, ValueError):
        return False


def _valid_scope(item):
    operations = item.get("permitted_operations")
    return (isinstance(operations, list)
            and all(isinstance(op, str) and op.strip() for op in operations)
            and isinstance(item.get("region"), str) and bool(item["region"].strip())
            and _pinned(item.get("scope_source")))


def advice_allowed(item):
    """Check advisory scope at this occurrence. This never grants edit authority."""
    if "permitted_operations" not in item and "scope_source" not in item:
        return item.get("scope_role") == "target"
    return (_valid_scope(item)
            and {"analyze", "advise"}.issubset(item["permitted_operations"]))


def _unlinked_references(item, claims):
    """A changed claim ID must not leave the procedure's reference check unused."""
    requirements = item.get("reference_requirements")
    if not isinstance(requirements, dict) or not requirements:
        return []
    linked = {key for key, claim in claims.items() if claim.get("evidence_group") in item.get("evidence_groups", [])}
    if "limit_check" in item:
        spec = item["limit_check"]
        linked.update((spec["observed"], spec["limit"]))
        if spec.get("whole_range") is True:
            linked.add(spec.get("coverage_claim_id"))
        for option in spec.get("adjustments", []):
            linked.update((option.get("travel"), option.get("method")))
            if isinstance(option.get("constraint_claim_ids"), list):
                linked.update(option["constraint_claim_ids"])
    else:
        linked.update(item.get("claim_ids", []))
        for option in item.get("alternatives", []):
            if isinstance(option, dict):
                linked.update(option.get("claim_ids", []))
    return [ident for ident in requirements if ident not in linked]


def _reference_issue(item, ident, claim):
    """Compare the procedure's required source and frame with the observation's own pin."""
    requirements = item.get("reference_requirements", {})
    if not isinstance(requirements, dict):
        return "invalid reference requirements"
    if ident not in requirements:
        return None
    expected = requirements[ident]
    if (not isinstance(expected, dict) or not _pinned(expected.get("source"))
            or not expected["source"].get("id") or not expected.get("reference")):
        return "missing required reference, source identity, locator or revision"
    source = claim.get("source") or {}
    actual = {"source": source, "reference": claim.get("reference", source.get("reference"))}
    if "reference" in source and not _same_value(source["reference"], actual["reference"]):
        return "claim and source identify different references"
    for group in ("source", "reference"):
        if not isinstance(expected[group], dict) or not isinstance(actual[group], dict):
            return f"missing {group}"
        for field, value in expected[group].items():
            observed = actual[group].get(field)
            if value is None or value == "" or not _same_value(observed, value):
                return f"{group}.{field} differs from the required basis"
    return None


def _compatible_claim(claim, item):
    return (_pinned(claim.get("source")) and claim.get("value") not in (None, "")
            and claim.get("applicability") == dict(scope=item["scope"], conditions=item["conditions"])
            and claim.get("conditions", item["conditions"]) == item["conditions"]
            and claim.get("compatible", True) is True)


def _repeated_basis(ids, claims):
    """Recognize a renamed claim or repeated original without equating a whole document."""
    from .state import encode
    seen = set()
    for ident in ids:
        claim = claims.get(ident, {})
        source = claim.get("source") or {}
        keys = [("claim", ident)]
        for field in ("evidence_id", "original_digest"):
            if claim.get(field):
                keys.append((field, encode(claim[field])))
        if _pinned(source):
            locator = source["locator"].strip()
            fingerprint = source.get("digest") or source.get("sha256")
            if fingerprint:
                keys.append(("content", fingerprint.lower(), locator))
            if source.get("id") and source.get("revision") is not None:
                keys.append(("source", encode([source.get("kb"), source["id"], source["revision"], locator])))
        if seen.intersection(keys):
            return True
        seen.update(keys)
    return False


def _exclusion_basis(option, claims, item, usable, primary):
    """One contrary observation can disprove a necessary condition."""
    expected = option.get("constraint_checks")
    rationale = option.get("constraint_rationale")
    ids = option.get("constraint_claim_ids")
    if (not isinstance(expected, dict) or not isinstance(ids, list)
            or not isinstance(rationale, str) or not rationale.strip()):
        return None
    for ident, required in expected.items():
        claim = claims.get(ident, {})
        if (ident not in ids or ident not in option.get("claim_ids", []) or ident not in usable
                or required is None or not _compatible_claim(claim, item)
                or claim.get("use") == "method_only"
                or claim.get("origin") in ("assumption", "analogy", "precedent")
                or _repeated_basis([*primary, ident], claims)):
            continue
        if not _same_value(claim["value"], required):
            return dict(claim_id=ident, required=required, observed=claim["value"], rationale=rationale)
    return None


def _constraint_issue(option, claims, constraint_ids):
    """Compare each declared interface or sequence requirement with its actual observation."""
    checks = option.get("constraint_checks", {})
    if not isinstance(checks, dict) or not isinstance(constraint_ids, list):
        return "Identify the constraint checks and their acceptance values."
    for ident, expected in checks.items():
        actual = claims.get(ident, {}).get("value")
        if ident not in constraint_ids or expected is None or not _same_value(actual, expected):
            return f"Verify constraint {ident}. Expected {expected!r}, observed {actual!r}."
    return None


def produce_characteristic_delivery(investigation, assessment):
    """Return grouped_delivery-compatible occurrence records.

    ``assessment`` contains ``characteristics``. Each row supplies the report
    occurrence fields plus optional ``claim_ids`` and ``missing_facts``. The
    procedure supplies applicable conditions, source requirements and scope.
    A limit check derives its verdict and correction from the investigation.
    Remedies require method and constraint evidence. Diagnoses require a
    separate diagnostic method and an applicable observation.
    """
    if type(investigation) is not dict or type(assessment) is not dict:
        raise ValueError("investigation and assessment must be objects")
    claims = {row.get("id"): row for row in investigation.get("claims", [])
              if type(row) is dict and isinstance(row.get("id"), str)}
    blocked = {ident for blocker in (*investigation.get("method_conflicts", []),
                                      *investigation.get("disposition", {}).get("conflicts", []))
               for ident in blocker.get("claim_ids", [])}
    unavailable = {group["group_id"] for group in investigation.get("evidence_handoff", [])
                   if group["coverage"] != "COMPLETE"}
    records = []
    required = ("id", "subject", "function", "scope", "scope_role", "verdict",
                "evidence_status", "action", "identity", "conditions")
    for index, item in enumerate(assessment.get("characteristics", [])):
        if type(item) is not dict:
            raise ValueError(f"characteristics[{index}] must be an object")
        if ("permitted_operations" in item or "scope_source" in item) and (
                not _valid_scope(item) or "analyze" not in item["permitted_operations"]):
            # Do not evaluate a protected interface, even when a neighbouring one uses the same part.
            record = {key: item[key] for key in (*required, "region", "scope_source", "permitted_operations")
                      if key in item}
            record.update(verdict="UNKNOWN", evidence_status="incomplete", evidence=[],
                          action="The specified scope excludes analysis of this interface.")
            if not _valid_scope(item):
                record.update(action="Identify the applicable region and source of permission.",
                              missing_facts=[dict(fact="region, permitted operations and scope source",
                                                  decision=item["subject"], impact="Cannot establish analysis scope.")])
            records.append(record)
            continue
        unlinked = _unlinked_references(item, claims)
        if "limit_check" in item:
            item = assess_limit(item, investigation)
        absent = [key for key in required if key not in item]
        if absent:
            raise ValueError(f"characteristics[{index}] lacks {', '.join(absent)}")
        can_advise = advice_allowed(item)
        alternatives = item.get("alternatives", []) if can_advise else []
        evidence = []
        cited_ids = list(item.get("claim_ids", []))
        primary = set(cited_ids)
        if "limit_check" in item:
            primary = {item["limit_check"][key] for key in ("observed", "limit")}
        alternative_ids = set()
        for alternative in alternatives:
            if type(alternative) is dict:
                alternative_ids.update(alternative.get("claim_ids", []))
                cited_ids.extend(alternative.get("claim_ids", []))
        for group in item.get("evidence_groups", []):
            matched = [key for key, claim in claims.items() if claim.get("evidence_group") == group]
            cited_ids.extend(matched or [f"group {group}"])
            primary.update(matched)
        cited_ids = list(dict.fromkeys(cited_ids))
        missing_claims = []
        evidence_claim_ids = set()
        mismatches = {ident: "no claim links this reference to the assessment" for ident in unlinked}
        contested = []
        for claim_id in cited_ids:
            claim = claims.get(claim_id)
            if (claim is None or claim.get("value") in (None, "") or claim.get("evidence_group") in unavailable
                    or not isinstance(claim.get("source"), dict) or not claim["source"].get("locator")):
                if claim_id not in alternative_ids or claim_id in primary:
                    missing_claims.append(claim_id)
                continue
            source = claim.get("source", {})
            issue = _reference_issue(item, claim_id, claim)
            if issue:
                mismatches[claim_id] = issue
            else:
                evidence_claim_ids.add(claim_id)
            locator = source["locator"]
            value = str(claim.get("value"))
            if claim.get("unit") and type(claim.get("value")) in (float, int):
                value += " " + str(claim["unit"])
            evidence.append({
                "source": ":".join(str(source.get(key, "")) for key in ("kb", "kind", "id")),
                "locator": str(locator), "revision": source.get("revision"),
                "unit": claim.get("unit"), "claim": value, "claim_id": claim_id,
                **{k: source[k] for k in ("title", "author", "issuer", "date", "link", "edition", "reference", "origin",
                                          "document_id", "derived_from") if k in source},
                **{k: claim[k] for k in ("origin", "quotation", "use", "reference", "permitted_use", "datum",
                                         "applicability", "derivation", "assumptions", "warning", "limits",
                                         "reason", "applicability_note") if k in claim},
                **({"reference_issue": issue, "applicability_note": f"Reference mismatch. {issue}."} if issue else {}),
                **({"digest": source.get("digest") or source.get("sha256")}
                   if source.get("digest") or source.get("sha256") else {}),
            })
            if claim_id in blocked:
                contested.append((claim_id, f"{value} ({evidence[-1]['source']}, {locator})"))
        record = {key: item[key] for key in required}
        record["evidence"] = evidence
        if contested:
            record["conflict"] = item.get("conflict") or (
                f"The sources disagree on {item['subject']}: " + "; ".join(text for _, text in contested))
            if len(contested) == len(evidence) and record["verdict"] in {"PASS", "FAIL"}:
                record.update(verdict="CONFLICT", evidence_status="conflict",
                              action="The claims disagree, and the record states no decision between them.")
        gaps = list(item.get("missing_facts", []))
        for ident, issue in mismatches.items():
            gaps.append(dict(fact=f"{ident} {issue}", decision=item["subject"],
                             impact="This observation cannot support the requested reference.",
                             next_action="Recover the observation at the required reference."))
        gaps.extend({"fact": f"investigation claim {claim_id}", "decision": "characteristic assessment",
                     "impact": "the claim is unavailable; no evidence transfer is made",
                     "next_action": "recover or register the claim"} for claim_id in missing_claims)
        if (unlinked or not primary or not primary.issubset(evidence_claim_ids)) and record["verdict"] in {"PASS", "FAIL"}:
            if not missing_claims and not mismatches:
                gaps.append(dict(fact="pinned observation", decision=item["subject"],
                                 impact="The verdict lacks a cited observation."))
            record.update(verdict="UNKNOWN", action="Recover the observation before deciding.")
        if gaps:
            record["missing_facts"] = gaps
            if record["evidence_status"] == "complete":
                record["evidence_status"] = "incomplete"
        feasible = []
        rejected = []
        undecided = []
        disputed = {claim_id for claim_id, _ in contested}
        reviewed = []
        for alternative in alternatives:
            if type(alternative) is not dict:
                continue
            supported_ids = alternative.get("claim_ids", [])
            method_claim_id = alternative.get("method_claim_id")
            method_claim = claims.get(method_claim_id, {})
            constraints = alternative.get("constraint_claim_ids",
                                          [i for i in supported_ids if i != method_claim_id and i not in primary])
            issue = _constraint_issue(alternative, claims, constraints or [])
            if item.get("question_type") == "cause" and "limit_check" not in item:
                # A diagnosis identifies a possible cause. It cannot size a remedy.
                basis_ok = (not constraints and not alternative.get("calculated_detail")
                            and any(ident != method_claim_id and ident in primary
                                    and claims.get(ident, {}).get("use") != "method_only"
                                    and claims.get(ident, {}).get("origin") not in
                                    ("assumption", "analogy", "precedent")
                                    for ident in supported_ids))
            else:
                basis_ok = (isinstance(constraints, list) and bool(constraints)
                            and method_claim_id not in constraints and not primary.intersection(constraints)
                            and set(constraints).issubset(supported_ids))
            repeated = _repeated_basis(dict.fromkeys([*primary, *supported_ids]), claims)
            if repeated:
                issue = "Recover independent evidence for the method and constraints."
            supported = (alternative.get("supported") is not False and not issue and basis_ok
                         and method_claim_id in supported_ids and method_claim.get("value")
                         and method_claim.get("use") == "method_only"
                         and all(ident in evidence_claim_ids and ident not in disputed
                                 and _compatible_claim(claims[ident], item)
                                 for ident in supported_ids))
            reviewed_option = dict(alternative)
            if alternative.get("feasible") is True and supported:
                detail = alternative.get("calculated_detail") if "limit_check" in item else None
                method_text = str(method_claim["value"])
                if detail:
                    method_text += " " + str(detail)
                feasible.append({**alternative, "method": method_text})
            else:
                exclusion = None
                if alternative.get("feasible") is False:
                    if "limit_check" in item and supported:
                        # assess_limit computes the travel shortfall from the verified observations.
                        exclusion = alternative["reason"]
                    elif "limit_check" not in item:
                        exclusion = _exclusion_basis(alternative, claims, item,
                                                     evidence_claim_ids - disputed, primary)
                if exclusion:
                    reviewed_option.update(supported=True, exclusion_basis=exclusion)
                    rejected.append(reviewed_option)
                else:
                    reason = issue or alternative.get("reason")
                    if alternative.get("feasible") is False:
                        if alternative.get("reason"):
                            reviewed_option["reported_reason"] = alternative["reason"]
                        reason = "Verify the failed constraint and its acceptance basis before exclusion."
                    reviewed_option.update(feasible=None, supported=False, reason=reason)
                    undecided.append(reviewed_option)
            reviewed.append(reviewed_option)
        if reviewed:
            record["alternatives"] = reviewed
        if record.get("conflict") or item.get("conflict") or item.get("owner_reserved"):
            record["conflict"] = (record.get("conflict") or item.get("conflict")
                                  or "The owner reserved method selection.")
        elif undecided and feasible:
            names = ", ".join(str(option["name"]) for option in undecided)
            gaps.append({"fact": f"examination of {names}", "decision": "selection of an alternative",
                         "impact": "an open alternative can change the selection",
                         "next_action": f"examine {names}"})
            record["missing_facts"] = gaps
            record["evidence_status"] = "incomplete"
            record["recommendation"] = None
        elif len(feasible) == 1 and record["verdict"] == "FAIL":
            chosen = feasible[0]
            record["method"] = chosen.get("method", chosen.get("name"))
            record["recommendation"] = {"alternative": chosen.get("name"),
                                         "basis": chosen.get("reason", "sole feasible supported alternative")}
        elif len(feasible) > 1:
            record["conflict"] = item.get("conflict") or "multiple feasible supported alternatives; selection authority is unresolved"
            record["recommendation"] = None
        elif alternatives:
            gaps.append({"fact": "feasible supported corrective method", "decision": "method selection",
                         "impact": "no alternative has both feasibility and supporting evidence",
                         "next_action": "obtain the missing constraint or supporting evidence"})
            record["missing_facts"] = gaps
            record["evidence_status"] = "incomplete"
        if rejected:
            record["excluded_alternatives"] = rejected
        if undecided:
            record["open_alternatives"] = undecided
        if can_advise and record["verdict"] == "FAIL" and not alternatives and item.get("method"):
            record["evidence_status"] = "incomplete"
            record.setdefault("missing_facts", []).append(dict(
                fact="method and constraint evidence", decision=item["subject"],
                impact="A suggested method alone cannot establish feasibility.",
                next_action="Identify a method source and verify the affected interfaces."))
        for key in ("figure", "calculations", "question", "requirement", "deviation", "point_verdict",
                    "consequence", "interfaces", "check", "conflict", "alternatives", "retain",
                    "reason", "continuation", "selection_policy", "recovery",
                    "observation", "notes", "technique", "rationale", "calculation_annex", "question_type",
                    "region", "scope_source", "permitted_operations", "reference_requirements"):
            if key == "alternatives" and not can_advise:
                continue
            if key in item and key not in record:
                record[key] = item[key]
        if "flags" in item:
            # The delivery can change the verdict and add gaps after the comparison.
            held = item["flags"]
            known = {row["field"] for row in held["missing"]}
            record["flags"] = dict(
                held, result=record["verdict"] if record["verdict"] != item["verdict"] else held["result"],
                missing=held["missing"] + [_missing(row["fact"], None, row["decision"])
                                           for row in record.get("missing_facts", []) if row["fact"] not in known])
            record["flags"]["information"] = "INCOMPLETE" if record["flags"]["missing"] else "COMPLETE"
        if record.get("missing_facts"):
            record.setdefault("recovery", item.get("continuation") or record["missing_facts"][0].get(
                "next_action", "Obtain the missing evidence for this decision."))
        records.append(record)
    return records


def assess_limit(item, investigation):
    """Derive a single-axis correction from pinned, same-unit bounds only. The field flags holds the three flags."""
    row, word, absent, sources = _assess_limit(item, investigation)
    if absent:
        names = _names(dict.fromkeys(entry["field"] for entry in absent), "and no")
        row["deviation"] += f" The records state no {names}. The comparison uses the stated values."
    row["flags"] = flags.flags(word, [*absent, *(_missing(gap["fact"], None, gap["decision"]) for gap in row["missing_facts"])],
                               sources, item.get("as_of"))
    return row


def _assess_limit(item, investigation):
    """Return the assessment, the word of its result, the absent inputs that the comparison leaves open, and the sources."""
    from decimal import Decimal
    from math import isfinite

    spec = item["limit_check"]
    claims = {r["id"]: r for r in investigation["claims"]}
    unit = spec["unit"]
    direction = spec["bound"]
    if direction not in ("minimum", "maximum") or not unit:
        raise ValueError("expected minimum or maximum and a unit")
    sign = 1 if direction == "maximum" else -1
    row = dict(item, verdict="UNKNOWN", evidence_status="incomplete",
               action="Recover the measurement and applicable limit.")
    for key in ("method", "recommendation", "alternatives", "selected_alternative",
                "deviation", "point_verdict", "requirement"):
        row.pop(key, None)
    row["claim_ids"] = [spec["observed"], spec["limit"]]
    gaps = list(item.get("missing_facts", []))
    row["missing_facts"] = gaps

    def gap(fact, decision, impact):
        gaps.append(dict(fact=fact, decision=decision, impact=impact))
        row["evidence_status"] = "incomplete"

    basis = dict(scope=item["scope"], conditions=item["conditions"])
    blocked = {i for conflict in investigation.get("disposition", {}).get("conflicts", [])
               + investigation.get("method_conflicts", []) for i in conflict.get("claim_ids", [])}

    unavailable = {group["group_id"] for group in investigation.get("evidence_handoff", [])
                   if group["coverage"] != "COMPLETE"}
    blocked.update(key for key, claim in claims.items() if claim.get("evidence_group") in unavailable)

    def read(key):
        claim = claims.get(key, {})
        value = claim.get("value")
        if (key in blocked or claim.get("applicability") != basis or claim.get("use") != "numeric"
                or not _pinned(claim.get("source"))
                or claim["source"].get("kind") in ("script", "program", "generator")
                or claim.get("origin") in ("assumption", "analogy", "precedent")
                or _reference_issue(item, key, claim)
                or not claim.get("quantity") or claim.get("unit") != unit or type(value) not in (int, float)
                or not isfinite(value)):
            return None
        return Decimal(str(value))

    observed, limit = map(read, row["claim_ids"])
    transfer = investigation.get("transfer", {})
    numeric = transfer.get("numeric", {})
    allowed = set(numeric.get("claim_ids", []))
    observed_claim = claims.get(spec["observed"], {})
    limit_claim = claims.get(spec["limit"], {})
    observed_datum = observed_claim.get("datum")
    limit_datum = limit_claim.get("datum")
    sources = [dict(claim["source"], label=ident) for ident, claim in zip(row["claim_ids"], (observed_claim, limit_claim))
               if isinstance(claim.get("source"), dict)]
    if observed_datum is None and isinstance(observed_claim.get("conditions"), dict):
        observed_datum = observed_claim["conditions"].get("datum")
    if limit_datum is None and isinstance(limit_claim.get("conditions"), dict):
        limit_datum = limit_claim["conditions"].get("datum")
    same_datum = ((observed_datum is None and limit_datum is None)
                  or (bool(observed_datum) and observed_datum == limit_datum))
    # The registered producer places verified conditions in applicability.
    # An additional explicit condition must agree with that same basis.
    same_conditions = all(claim.get("conditions", claim.get("applicability", {}).get("conditions"))
                          == item["conditions"] for claim in (observed_claim, limit_claim))
    same_quantity = (bool(observed_claim.get("quantity"))
                     and observed_claim.get("quantity") == limit_claim.get("quantity"))
    if _repeated_basis(row["claim_ids"], claims):
        gap("independent observation and limit", item["subject"],
            "The same evidence supplies the observation and its acceptance limit.")
        return row, "UNKNOWN", [], sources
    if (None in (observed, limit) or spec["observed"] == spec["limit"] or _unlinked_references(item, claims)
            or not same_quantity or not same_datum or not same_conditions
            or numeric.get("status") != "AVAILABLE"
            or not allowed.issuperset(row["claim_ids"]) or item.get("conflict")):
        gap("applicable same-unit numeric evidence with matching quantity, datum and conditions",
            item["subject"], "Cannot compare the observation.")
        return row, "UNKNOWN", [], sources
    uncertainty = spec.get("uncertainty", {})
    if "uncertainty" in spec:
        try:
            from decimal import InvalidOperation
            lower = Decimal(str(uncertainty["lower"]))
            upper = Decimal(str(uncertainty["upper"]))
            if (not lower.is_finite() or not upper.is_finite() or lower < 0 or upper < 0
                    or uncertainty.get("unit") != unit):
                raise ValueError
        except (InvalidOperation, KeyError, TypeError, ValueError):
            gap("valid asymmetric uncertainty bounds in the comparison unit", item["subject"],
                "The measurement uncertainty cannot be applied.")
            return row, "UNKNOWN", [], sources
    else:
        lower = upper = None
    delta = (observed - limit) * sign
    deviation = f"Observed {observed} {unit}."
    if lower is not None:
        deviation = f"Observed {observed} {unit} with uncertainty -{lower}/+{upper} {unit}."
    row.update(requirement=f"{direction.capitalize()} {limit} {unit}.",
               deviation=deviation, evidence_status="incomplete" if gaps else "complete")
    absent = [_missing("uncertainty", ident, "the comparison with the limit")
              for ident in row["claim_ids"][:1] if lower is None]
    absent += [_missing("datum", ident, "the comparison with the limit")
               for ident in row["claim_ids"][:2] if observed_datum is None]
    lower = lower if lower is not None else Decimal("0")
    upper = upper if upper is not None else Decimal("0")
    worst_delta = ((observed + upper - limit) if sign == 1
                   else (limit - (observed - lower)))
    best_delta = ((observed - lower - limit) if sign == 1
                  else (limit - (observed + upper)))
    if best_delta <= 0 < worst_delta:
        point_verdict = "FAIL" if delta > 0 else "PASS"
        gap("uncertainty interval relative to the limit", item["subject"],
            f"Point assessment {point_verdict} is retained; the limit verdict remains unresolved.")
        row.update(verdict="UNKNOWN", point_verdict=point_verdict,
                   action="Resolve the limit decision using the applicable uncertainty rule.")
        return row, "INCONCLUSIVE", absent, sources
    if worst_delta <= 0:
        if spec.get("whole_range") is True:
            coverage_id = spec.get("coverage_claim_id")
            coverage = claims.get(coverage_id, {})
            if (coverage_id in blocked or not _compatible_claim(coverage, item)
                    or coverage.get("use") != "coverage" or coverage.get("value") is not True
                    or not isinstance(coverage.get("reason"), str) or not coverage["reason"].strip()
                    or coverage.get("origin") in ("assumption", "analogy", "precedent")
                    or _reference_issue(item, coverage_id, coverage)
                    or _repeated_basis([*row["claim_ids"], coverage_id], claims)):
                gap("coverage of the full operating range", item["subject"],
                    "Passing samples alone cannot prove compliance throughout the range.")
                row.update(point_verdict="PASS", action="Verify coverage of the full operating range.")
                return row, "UNKNOWN", absent, sources
            row["claim_ids"].append(coverage_id)
        row.update(verdict="PASS", action=f"Retain the measured {item['subject']}.")
        return row, "PASS", absent, sources
    verb = "Reduce" if sign == 1 else "Increase"
    required_change = worst_delta
    row.update(verdict="FAIL", action=f"{verb} {item['subject']} by at least {required_change} {unit}.")
    if not advice_allowed(item):
        row["action"] = "Record the boundary condition and review the affected target."
        return row, "FAIL", absent, sources
    for field in ("consequence", "interfaces", "check"):
        if not item.get(field):
            gap(field, "correction", "Complete the engineering assessment before choosing a method.")
    options = []
    methods = transfer.get("method", {})
    for adjustment in spec.get("adjustments", []):
        travel, method = adjustment["travel"], adjustment["method"]
        ids = [travel, method]
        row["claim_ids"].extend(ids)
        available = read(travel)
        conditions = adjustment.get("requires")
        actual = spec.get("application", {})
        applicable = (isinstance(conditions, dict) and bool(conditions) and isinstance(actual, dict)
                      and all(v is not None and type(actual.get(k)) is type(v) and actual[k] == v
                              for k, v in conditions.items()))
        raw_constraint_ids = adjustment.get("constraint_claim_ids", [])
        constraint_ids = raw_constraint_ids if isinstance(raw_constraint_ids, list) else []
        row["claim_ids"].extend(constraint_ids)
        ids.extend(constraint_ids)
        constraint_claims = [claims.get(ident, {}) for ident in constraint_ids]
        travel_claim = claims.get(travel, {})
        travel_datum = travel_claim.get("datum")
        if travel_datum is None and isinstance(travel_claim.get("conditions"), dict):
            travel_datum = travel_claim["conditions"].get("datum")
        same_axis = (travel_claim.get("conditions", travel_claim.get("applicability", {}).get("conditions"))
                     == item["conditions"]
                     and travel_claim.get("quantity") == observed_claim.get("quantity")
                     and travel_datum == observed_datum)
        reserved = {method, travel, spec["observed"], spec["limit"]}
        issue = _constraint_issue(adjustment, claims, constraint_ids)
        constraints_supported = (isinstance(raw_constraint_ids, list) and bool(constraint_ids)
                                 and not issue and not reserved.intersection(constraint_ids)
                                 and all(_compatible_claim(claim, item)
                                         and not _reference_issue(item, ident, claim)
                                         and ident not in blocked
                                         for ident, claim in zip(constraint_ids, constraint_claims)))
        supported = (len(reserved) == 4 and same_axis and available is not None and available >= 0
                     and _compatible_claim(claims.get(method, {}), item)
                     and not _reference_issue(item, method, claims.get(method, {}))
                     and travel in allowed and methods.get("status") == "AVAILABLE"
                     and method not in blocked and method in methods.get("claim_ids", [])
                     and claims.get(method, {}).get("value") and claims.get(method, {}).get("use") == "method_only"
                     and adjustment.get("direction") == verb.lower() and applicable and constraints_supported
                     and adjustment.get("one_to_one") is True and adjustment.get("compatible") is True)
        if _repeated_basis([spec["observed"], spec["limit"], *ids], claims):
            issue = "Recover independent evidence for the method, travel and constraints."
            supported = False
        if not supported:
            options.append(dict(name=adjustment["name"], feasible=None, supported=False,
                                reason=issue or "Verify source applicability, direction, travel and interface compatibility."))
            continue
        options.append(dict(name=adjustment["name"], feasible=available >= required_change,
                            claim_ids=ids + [spec["observed"], spec["limit"]],
                            method_claim_id=method, constraint_claim_ids=constraint_ids,
                            calculated_detail=f"Target adjustment {required_change} {unit}.",
                            reason=f"Available travel {available} {unit}. Required travel {required_change} {unit}."))
    if not options:
        gap("applicable adjustment and travel", "method selection", "The required change is known. Its feasibility is open.")
    row["alternatives"] = options
    return row, "FAIL", absent, sources


def combine_investigations(results):
    """Keep independent checks separate until each transfer has passed its own review."""
    merged = dict(claims=[], transfer={}, disposition={"conflicts": []}, method_conflicts=[],
                  evidence_handoff=[])
    seen = set()
    for result in results:
        for claim in result["claims"]:
            if claim["id"] in seen:
                raise ValueError("duplicate claim across investigations")
            seen.add(claim["id"])
            merged["claims"].append(claim)
        merged["disposition"]["conflicts"].extend(result["disposition"].get("conflicts", []))
        for field in ("method_conflicts", "evidence_handoff"):
            merged[field].extend(result.get(field, []))
        for kind in ("numeric", "method"):
            part = result["transfer"][kind]
            target = merged["transfer"].setdefault(kind, dict(status="NONE", claim_ids=[]))
            if part["status"] == "AVAILABLE":
                local = {c["id"] for c in result["claims"]}
                if not local.issuperset(part["claim_ids"]):
                    raise ValueError("transfer references a different investigation")
                target["status"] = "AVAILABLE"
                target["claim_ids"].extend(part["claim_ids"])
    return merged
