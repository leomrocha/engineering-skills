"""Weigh options, select a test that separates causes, and build report delivery records.

weigh and next_test are pure functions. They give a recommendation with its reasons and counter reasons. They never
decide: each result states final_decision "owner". Claims that disagree stay in the result.
"""
from itertools import product
import math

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


def _scores(options, goals, claims, state):
    """Score ranges between 0 and 1, the contradictions and the absent evidence.

    A score is the ratio to the best value. Two sources with two values give a range that holds both. An absent value
    gives the range 0 to 1.
    """
    from .reporting import in_base_unit, values_agree

    scores, contradictions, unknown = {}, [], []
    for goal in goals:
        ident, ranges, dimensions = goal["id"], {}, set()
        for option in options:
            rows = [row for row in claims.values() if row["option_id"] == option and row.get("criterion_id") == ident
                    and row.get("value") is not None and state[row["id"]] != "defeated"]
            if not rows:
                unknown.append(dict(option_id=option, criterion_id=ident))
                continue
            bounds = []
            for row in rows:
                value = row["value"] if isinstance(row["value"], list) else [row["value"]] * 2
                _check(len(value) == 2 and all(type(v) in (int, float) and math.isfinite(v) for v in value)
                       and value[0] <= value[1], f"claim {row['id']}: expected a number or a range [low, high]")
                converted = [in_base_unit(v, row.get("unit"), row.get("uncertainty", 0)) for v in value]
                dimensions.add(converted[0][0])
                bounds.append((converted[0][1] - converted[0][2], converted[1][1] + converted[1][2]))
            ranges[option] = (min(low for low, _ in bounds), max(high for _, high in bounds))
            if max(low for low, _ in bounds) > min(high for _, high in bounds) + 1e-9 * max(map(abs, ranges[option])):
                contradictions.append(dict(option_id=option, criterion_id=ident, claim_ids=[row["id"] for row in rows],
                                           values=[row["value"] for row in rows],
                                           evidence_ids=[row.get("evidence_id") for row in rows]))
        _check(len(dimensions) < 2, f"criterion {ident}: the claims use units that do not convert")
        lower = goal.get("direction", "higher") == "lower"
        ends = [end for pair in ranges.values() for end in pair]
        least, most = (min(ends), max(ends)) if ends else (0, 0)

        def score(value):
            if least < 0 or lower and least == 0:  # no ratio exists: use the position in the range
                place = (value - least) / (most - least) if most > least else 1
                return 1 - place if lower else place
            if lower:
                return least / value if value > least else 1
            return value / most if most else 1

        for option in options:
            pair = [score(end) for end in ranges[option]] if option in ranges else [0, 1]
            scores[option, ident] = (min(pair), max(pair))
    return scores, contradictions, unknown


def _weightings(goals):
    """The corners of the permitted weights. Without a weight, each goal alone is a corner: each weighting is possible."""
    if not any("weight" in goal for goal in goals):
        return [[float(i == j) for j in range(len(goals))] for i in range(len(goals))]
    _check(len(goals) <= MAX_WEIGHTED_GOALS, f"at most {MAX_WEIGHTED_GOALS} goals can have weights")
    ranges = []
    for goal in goals:
        weight = goal.get("weight", [0, 1])
        weight = weight if isinstance(weight, list) else [weight, weight]
        _check(len(weight) == 2 and all(type(w) in (int, float) for w in weight) and 0 <= weight[0] <= weight[1] < math.inf,
               f"criterion {goal['id']}: expected a weight or a range [low, high]")
        ranges.append(weight)
    corners = [[w / sum(corner) for w in corner] for corner in product(*ranges) if sum(corner) > 0]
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


def _excluded_causes(options, tests, observations):
    """Causes whose prediction differs from each observed result of one test. An assumption excludes no cause."""
    results = {}
    for row in observations:
        _check(row.get("test_id") in tests, f"observation of an unknown test {row.get('test_id')}")
        if row.get("origin") == "assumption":
            continue
        results.setdefault(row["test_id"], []).append(row["result"])
    excluded = {}
    for test_id, seen in results.items():
        for option, prediction in tests[test_id].get("predictions", {}).items():
            if option in options and prediction not in seen:
                excluded.setdefault(option, []).append(test_id)
    return excluded, [dict(test_id=key, values=seen) for key, seen in results.items() if any(v != seen[0] for v in seen)]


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


def weigh(question):
    """Weigh the options of one question, and add the effect of each contradiction and of each proposed weight.

    conflict_effect gives the recommendation for each side of each contradiction between values.
    without_proposals gives the recommendation without the weights and grades that lack set_by "owner".
    """
    result = _weigh(question)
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
                              option_id=_weigh(dict(question, claims=kept))["recommendation"]["option_id"]))
        effects.append(dict(option_id=row["option_id"], criterion_id=row["criterion_id"], sides=sides,
                            changes_recommendation=len({side["option_id"] for side in sides}) > 1))
    result["conflict_effect"] = effects
    reduced = _without_proposals(question)
    if reduced is not None:
        other = _weigh(reduced)
        result["without_proposals"] = dict(option_id=other["recommendation"]["option_id"], close_options=other["close_options"])
        if other["recommendation"]["option_id"] != result["recommendation"]["option_id"]:
            result["recommendation"]["reason"] += " This result depends on weights or grades that the owner did not set."
    return result


def _weigh(question):
    """Weigh the options of one question and return a recommendation with its reasons, or the open options.

    question holds options (id, statement) and optionally question_type ("design", "value" or "cause"), criteria,
    claims, tests and observations.
    criteria: a string, or id, kind ("goal" or "constraint"), direction ("higher" or "lower") and weight [low, high].
    claims: id, option_id, side ("for" or "against"), text, evidence_id, and optionally criterion_id, value with unit
    and uncertainty, grade (1 is the strongest) with grade_basis, and attacks (the claim IDs that it refutes).
    observations: test_id, result, evidence_id, and optionally origin ("assumption" excludes nothing).
    An accepted claim against a constraint excludes the option. A disputed constraint gives no recommendation for the
    option. Only an observation excludes a cause, and a cause question always keeps the option "other".
    """
    _check(type(question) is dict, "expected a question object")
    kind = question.get("question_type", "design")
    _check(kind in ("design", "value", "cause"), "unknown question_type")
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
    goals = [row for row in criteria.values() if row.get("kind", "goal") == "goal"]
    excluded, contradictions = _excluded_causes(options, tests, question.get("observations", []))
    disputed = {}
    for row in criteria.values():
        if row.get("kind", "goal") != "constraint" or kind == "cause":
            continue
        for option in options:
            stated = [c for c in claims.values() if c["option_id"] == option and c.get("criterion_id") == row["id"]]
            sides = {side: [c["id"] for c in stated if c["side"] == side and state[c["id"]] == "accepted"]
                     for side in ("for", "against")}
            unsettled = [c["id"] for c in stated if c["side"] == "against" and state[c["id"]] == "undecided"]
            if unsettled or sides["for"] and sides["against"]:
                disputed[option] = unsettled + sides["against"]
            if sides["for"] and sides["against"]:
                contradictions.append(dict(option_id=option, criterion_id=row["id"],
                                           claim_ids=sides["for"] + sides["against"]))
            elif sides["against"]:
                excluded.setdefault(option, []).extend(sides["against"])
    viable = [option for option in options if option not in excluded]
    scores, differing, unknown = _scores(viable, goals, claims, state)
    contradictions += differing
    beaten = _dominated(viable, goals, scores, margin)
    close = [option for option in viable if option not in beaten]
    support = []
    for option in viable:
        rows = [c for c in claims.values() if c["option_id"] == option and c["side"] == "for" and state[c["id"]] != "defeated"]
        support.append(dict(option_id=option, best_grade=min((c["grade"] for c in rows if "grade" in c), default=None),
                            independent_sources=len({c["evidence_id"] for c in rows})))
    selected, reason = None, None
    named = [option for option in close if option != "other"] if kind == "cause" else close
    if kind == "value" and len(close) > 1:
        graded = [row for row in support if row["option_id"] in close and row["best_grade"]]
        best = [row for row in graded if row["best_grade"] == min(r["best_grade"] for r in graded)]
        if len(best) == 1:
            selected = best[0]["option_id"]
            reason = f"{selected} has the strongest evidence grade ({best[0]['best_grade']}). The other values stay possible."
    elif kind == "cause":
        confirmed = {row["test_id"] for row in question.get("observations", [])
                     if row.get("origin") != "assumption" and len(named) == 1 and tests[row["test_id"]].get("predictions", {}).get(named[0]) == row["result"]}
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
            weighted = any("weight" in goal for goal in goals)
            reason = (f"{selected} equals or exceeds each other option "
                      + ("in the full range of the weights." if weighted else "on each criterion."))
    if selected in disputed:
        selected = None
    # A criterion on which another open or beaten option has a higher score is a reason against the selected option.
    leaders = {goal["id"]: max(viable, key=lambda o: sum(scores[o, goal["id"]])) for goal in goals if viable}
    better = [dict(criterion_id=goal["id"], better_option=leaders[goal["id"]]) for goal in goals
              if selected and scores[leaders[goal["id"]], goal["id"]][0] > scores[selected, goal["id"]][1] + 1e-9]
    needs = []
    if selected is None:
        absent = sorted({row["criterion_id"] for row in unknown if row["option_id"] in close})
        if absent:
            needs.append("evidence on " + ", ".join(absent))
        if contradictions or disputed:
            needs.append("a decision on the claims that disagree")
        if kind == "cause":
            needs.append("a test that separates the open causes")
        elif kind == "design" and len(set(leaders.values())) > 1 and not any("weight" in goal for goal in goals):
            needs.append("the weight of " + ", ".join(leaders))
        names = ", ".join(f"{option} ({', '.join(disputed[option])})" for option in close if option in disputed)
        reason = ((f"A constraint of {names} is disputed. " if names else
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
        support=support, contradictions=contradictions, unknown=unknown, needs=needs,
        undecided_claims=[ident for ident in claims if state[ident] == "undecided"],
        defeated_claims=[dict(claim_id=ident, defeated_by=sorted(a for a in attackers[ident] if state[a] == "accepted"))
                         for ident in claims if state[ident] == "defeated"],
        assumed_observations=[row["test_id"] for row in question.get("observations", []) if row.get("origin") == "assumption"],
        margin=margin, final_decision="owner")


def next_test(question):
    """Return the test whose predictions separate the most pairs of open causes. Risk and then cost break a tie.

    A test holds id, predictions (option ID to expected result), and optionally risk and cost as numbers. A cause
    without a prediction is not separated. An observed test does not come again.
    """
    tests = _keyed(question.get("tests", []), "tests")
    open_causes = [option for option in weigh(dict(question, question_type="cause"))["close_options"] if option != "other"]
    observed = {row["test_id"] for row in question.get("observations", []) if row.get("origin") != "assumption"}
    ranked = []
    for ident, test in tests.items():
        predictions = test.get("predictions", {})
        known = [option for option in open_causes if option in predictions]
        pairs = [[a, b] for i, a in enumerate(known) for b in known[i + 1:] if predictions[a] != predictions[b]]
        if pairs and ident not in observed:
            ranked.append((-len(pairs), test.get("risk", 0), test.get("cost", 0), ident, pairs,
                           [option for option in open_causes if option not in predictions]))
    ranked.sort(key=lambda row: row[:4])
    if not ranked:
        return dict(test_id=None, separates=[], without_prediction=open_causes, other_tests=[],
                    reason="No test separates the open causes.", final_decision="owner")
    best = ranked[0]
    return dict(test_id=best[3], separates=best[4], without_prediction=best[5], other_tests=[row[3] for row in ranked[1:]],
                reason=f"{best[3]} separates {-best[0]} of {len(open_causes) * (len(open_causes) - 1) // 2} pairs of open causes.",
                final_decision="owner")


DIRECTIONS = ("at_least", "at_most", "equal")


def answer(question):
    """Weigh one question. A cause question with tests also returns the next test."""
    result = dict(question=question, weighing=weigh(question))
    if question.get("question_type") == "cause" and question.get("tests"):
        result["next_test"] = next_test(question)
    return result


def _measure(row, name):
    _check(type(row) is dict and type(row.get("value")) in (int, float) and math.isfinite(row["value"])
           and isinstance(row.get("unit"), str) and row["unit"], f"{name}: expected a finite value and a unit")
    uncertainty = row.get("uncertainty", 0)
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
    lines = [f"Question: {result['question_id']}", f"Your choice: {result['option_id']}",
             "Your reasons: " + "; ".join(record["reasons"]),
             f"Recommendation: {recommended['option_id'] or 'none'}. {recommended['reason']}"]
    lines += [f"Not chosen: {row['option_id']}. {row['reason'] or 'No reason stated.'}" for row in result["rejected"]]
    lines += [f"Claims that disagree on {row.get('criterion_id', row.get('test_id'))}: {', '.join(map(str, row.get('values', row.get('claim_ids', []))))}"
              for row in weighed["contradictions"]]
    return lines


def compare_outcome(expected, record):
    """Compare a later observation with the expected outcome: met, not_met or unknown.

    unknown means that the uncertainty of the observation reaches over the limit, or that the units do not convert.
    """
    from .reporting import in_base_unit

    _check(isinstance(record.get("evidence_id"), str) and record["evidence_id"], "an outcome needs an evidence_id")
    observed = _measure(record.get("observed"), "observed")
    if expected is None:
        return dict(result="unknown", reason="the decision states no expected outcome", reopen=False)
    want, limit, tolerance = in_base_unit(expected["value"], expected["unit"], expected.get("uncertainty", 0))
    have, value, spread = in_base_unit(observed["value"], observed["unit"], observed.get("uncertainty", 0))
    if want != have:
        return dict(result="unknown", reason="the units do not convert", reopen=False)
    tolerance += 1e-9 * max(abs(limit), abs(value))
    low, high = value - spread, value + spread
    inside = {"at_least": (limit - tolerance, math.inf), "at_most": (-math.inf, limit + tolerance),
              "equal": (limit - tolerance, limit + tolerance)}[expected["direction"]]
    if inside[0] <= low and high <= inside[1]:
        return dict(result="met", reason="the observation is inside the expected range", reopen=False)
    if high < inside[0] or low > inside[1]:
        return dict(result="not_met", reason="the observation is outside the expected range", reopen=True)
    return dict(result="unknown", reason="the uncertainty of the observation reaches over the limit", reopen=False)


def choice_states(events, actor):
    """The current choice of each question of one actor, with its outcomes.

    status is open (an expected outcome waits for an observation), recorded, met, unknown or reopen.
    """
    rows = sorted((event for event in events.values() if event.get("actor") == actor), key=lambda event: event["sequence"])
    current = {}
    for event in rows:
        if event["record"].get("action") == "select_option":
            current[event["result"]["question_id"]] = event
    outcomes = {}
    for event in rows:
        if event["record"].get("action") == "outcome":
            outcomes.setdefault(event["record"]["decision_event_id"], []).append(event)
    result = []
    for question_id, event in current.items():
        seen = outcomes.get(event["record"]["event_id"], [])
        if seen:
            last = seen[-1]["result"]["result"]
            status = "reopen" if any(row["result"]["reopen"] for row in seen) else last
        else:
            status = "open" if event["record"].get("expected_outcome") else "recorded"
        result.append(dict(question_id=question_id, object=event["result"]["object"], option_id=event["result"]["option_id"],
                           event_id=event["record"]["event_id"], status=status,
                           agrees_with_recommendation=event["result"]["agrees_with_recommendation"],
                           outcome_event_ids=[row["record"]["event_id"] for row in seen]))
    return result


def produce_characteristic_delivery(investigation, assessment):
    """Return grouped_delivery-compatible occurrence records.

    ``assessment`` contains ``characteristics``. Each row supplies the report
    occurrence fields plus optional ``claim_ids`` and ``missing_facts``. The
    function carries only cited investigation claims and leaves recommendations
    and feasibility judgments to the supplied assessment.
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
        absent = [key for key in required if key not in item]
        if absent:
            raise ValueError(f"characteristics[{index}] lacks {', '.join(absent)}")
        evidence = []
        cited_ids = list(item.get("claim_ids", []))
        for group in item.get("evidence_groups", []):
            matched = [key for key, claim in claims.items() if claim.get("evidence_group") == group]
            cited_ids.extend(matched or [f"group {group}"])
        cited_ids = list(dict.fromkeys(cited_ids))
        missing_claims, contested = [], []
        for claim_id in cited_ids:
            claim = claims.get(claim_id)
            if (claim is None or claim.get("evidence_group") in unavailable
                    or not claim.get("source", {}).get("locator")):
                missing_claims.append(claim_id)
                continue
            source = claim.get("source", {})
            locator = source["locator"]
            value = str(claim.get("value"))
            if claim.get("unit") and type(claim.get("value")) in (float, int):
                value += " " + str(claim["unit"])
            evidence.append({
                "source": ":".join(str(source.get(key, "")) for key in ("kb", "kind", "id")),
                "locator": str(locator), "revision": source.get("revision"),
                "unit": claim.get("unit"), "claim": value,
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
                              action="Choose between the claims that disagree, or obtain a further observation.")
        gaps = list(item.get("missing_facts", []))
        gaps.extend({"fact": f"investigation claim {claim_id}", "decision": "characteristic assessment",
                     "impact": "the claim is unavailable; no evidence transfer is made",
                     "next_action": "recover or register the claim"} for claim_id in missing_claims)
        if not evidence and record["verdict"] in {"PASS", "FAIL"}:
            if not missing_claims:
                gaps.append(dict(fact="pinned observation", decision=item["subject"],
                                 impact="The verdict lacks a cited observation."))
            record.update(verdict="UNKNOWN", action="Recover the observation before deciding.")
        if gaps:
            record["missing_facts"] = gaps
            if record["evidence_status"] == "complete":
                record["evidence_status"] = "incomplete"
        alternatives = item.get("alternatives", [])
        feasible = []
        rejected = []
        undecided = []
        disputed = {claim_id for claim_id, _ in contested}
        for alternative in alternatives:
            if type(alternative) is not dict:
                continue
            supported_ids = alternative.get("claim_ids", cited_ids)
            supported = (alternative.get("supported") is not False and bool(supported_ids)
                         and all(ident in cited_ids and ident not in missing_claims and ident not in disputed
                                 for ident in supported_ids))
            if alternative.get("feasible") is True and supported:
                feasible.append(alternative)
            else:
                # Only a statement that the option is infeasible excludes it. An option without an examination or
                # without evidence stays open.
                (rejected if alternative.get("feasible") is False else undecided).append(
                    {"name": alternative.get("name"), "reason": alternative.get("reason"),
                     "feasible": alternative.get("feasible"), "supported": supported})
        selected = item.get("selected_alternative")
        if selected and item.get("selection_policy"):
            feasible = [option for option in feasible if option["name"] == selected]
        chosen_by_owner = bool(selected and item.get("selection_policy") and feasible)
        if record.get("conflict") or item.get("conflict") or item.get("owner_reserved"):
            record["conflict"] = (record.get("conflict") or item.get("conflict")
                                  or "The owner reserved method selection.")
        elif undecided and feasible and not chosen_by_owner:
            names = ", ".join(str(option["name"]) for option in undecided)
            gaps.append({"fact": f"examination of {names}", "decision": "selection of an alternative",
                         "impact": "an open alternative can change the selection",
                         "next_action": f"examine {names}"})
            record["missing_facts"] = gaps
            record["evidence_status"] = "incomplete"
            record["recommendation"] = None
        elif len(feasible) == 1:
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
        for key in ("requirement", "deviation", "consequence", "method", "interfaces", "check",
                    "conflict", "alternatives", "recommendation", "retain",
                    "reason", "continuation", "selection_policy", "recovery", "selected_alternative"):
            if key in {"method", "recommendation"} and (alternatives or record.get("conflict") or not evidence):
                continue
            if key in item and key not in record:
                record[key] = item[key]
        if record.get("missing_facts"):
            record.setdefault("recovery", item.get("continuation") or record["missing_facts"][0].get(
                "next_action", "Obtain the missing evidence for this decision."))
        records.append(record)
    return records
