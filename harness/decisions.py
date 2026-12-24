"""Build characteristic-level report delivery records from supplied assessment."""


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
        if "limit_check" in item:
            item = assess_limit(item, investigation)
        absent = [key for key in required if key not in item]
        if absent:
            raise ValueError(f"characteristics[{index}] lacks {', '.join(absent)}")
        evidence = []
        cited_ids = list(item.get("claim_ids", []))
        alternative_ids = set()
        for alternative in item.get("alternatives", []):
            if type(alternative) is dict:
                alternative_ids.update(alternative.get("claim_ids", []))
                cited_ids.extend(alternative.get("claim_ids", []))
        for group in item.get("evidence_groups", []):
            matched = [key for key, claim in claims.items() if claim.get("evidence_group") == group]
            cited_ids.extend(matched or [f"group {group}"])
        cited_ids = list(dict.fromkeys(cited_ids))
        missing_claims = []
        evidence_claim_ids = set()
        for claim_id in cited_ids:
            claim = claims.get(claim_id)
            if (claim is None or claim_id in blocked or claim.get("evidence_group") in unavailable
                    or not claim.get("source", {}).get("locator")):
                if claim_id not in alternative_ids:
                    missing_claims.append(claim_id)
                continue
            source = claim.get("source", {})
            evidence_claim_ids.add(claim_id)
            locator = source["locator"]
            value = str(claim.get("value"))
            if claim.get("unit") and type(claim.get("value")) in (float, int):
                value += " " + str(claim["unit"])
            evidence.append({
                "source": ":".join(str(source.get(key, "")) for key in ("kb", "kind", "id")),
                "locator": str(locator), "revision": source.get("revision"),
                "unit": claim.get("unit"), "claim": value,
                **({"digest": source.get("digest") or source.get("sha256")}
                   if source.get("digest") or source.get("sha256") else {}),
            })
        record = {key: item[key] for key in required}
        record["evidence"] = evidence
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
        for alternative in alternatives:
            if type(alternative) is not dict:
                continue
            supported_ids = alternative.get("claim_ids", [])
            method_claim_id = alternative.get("method_claim_id")
            method_claim = claims.get(method_claim_id, {})
            supported = (alternative.get("supported") is not False and bool(supported_ids)
                         and method_claim_id in supported_ids and method_claim.get("value")
                         and method_claim.get("use") == "method_only"
                         and any(method_claim.get("source", {}).get(key) is not None
                                 for key in ("revision", "digest", "sha256"))
                         and all(ident in evidence_claim_ids
                                 and claims.get(ident, {}).get("applicability") ==
                                 dict(scope=item["scope"], conditions=item["conditions"])
                                 and any(claims.get(ident, {}).get("source", {}).get(key) is not None
                                         for key in ("revision", "digest", "sha256"))
                                 for ident in supported_ids))
            if alternative.get("feasible") is True and supported:
                detail = alternative.get("calculated_detail")
                method_text = str(method_claim["value"])
                if detail:
                    method_text += " " + str(detail)
                feasible.append({**alternative, "method": method_text})
            else:
                rejected.append({"name": alternative.get("name"), "reason": alternative.get("reason"),
                                 "feasible": alternative.get("feasible"), "supported": supported})
        # Caller-supplied selection and policy text do not break a supported tie.
        if item.get("conflict") or item.get("owner_reserved"):
            record["conflict"] = item.get("conflict") or "The owner reserved method selection."
        elif len(feasible) == 1 and not (item.get("limit_check") and record["verdict"] != "FAIL"):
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
        for key in ("figure", "calculations", "question", "requirement", "deviation", "point_verdict", "consequence", "method", "interfaces", "check",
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


def assess_limit(item, investigation):
    """Derive a single-axis correction from pinned, same-unit bounds only."""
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
    for key in ("method", "recommendation", "alternatives", "selected_alternative"):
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
        if (key in blocked or claim.get("applicability") != basis
                or not claim.get("quantity") or claim.get("unit") != unit or type(value) not in (int, float)
                or not isfinite(value) or not claim.get("source", {}).get("locator")
                or not any(claim["source"].get(k) is not None for k in ("revision", "digest", "sha256"))):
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
    if (None in (observed, limit) or spec["observed"] == spec["limit"]
            or not same_quantity or not same_datum or not same_conditions
            or numeric.get("status") != "AVAILABLE"
            or not allowed.issuperset(row["claim_ids"]) or item.get("conflict")):
        gap("applicable same-unit numeric evidence with matching quantity, datum and conditions",
            item["subject"], "Cannot compare the observation.")
        return row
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
            return row
    else:
        lower = upper = None
    delta = (observed - limit) * sign
    deviation = f"Observed {observed} {unit}."
    if lower is not None:
        deviation = f"Observed {observed} {unit} with uncertainty -{lower}/+{upper} {unit}."
    row.update(requirement=f"{direction.capitalize()} {limit} {unit}.",
               deviation=deviation, evidence_status="incomplete" if gaps else "complete")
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
        return row
    if worst_delta <= 0:
        row.update(verdict="PASS", action=f"Retain the measured {item['subject']}.")
        return row
    verb = "Reduce" if sign == 1 else "Increase"
    required_change = worst_delta
    row.update(verdict="FAIL", action=f"{verb} {item['subject']} by at least {required_change} {unit}.")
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
        applicable = (isinstance(conditions, dict) and bool(conditions)
                      and all(v is not None and actual.get(k) == v for k, v in conditions.items()))
        method_source = claims.get(method, {}).get("source", {})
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
        constraints_supported = (isinstance(raw_constraint_ids, list) and bool(constraint_ids)
                                 and not reserved.intersection(constraint_ids)
                                 and all(claim.get("source", {}).get("locator")
                                         and claim.get("value") not in (None, "")
                                         and claim.get("compatible") is not False
                                         and any(claim["source"].get(k) is not None
                                                 for k in ("revision", "digest", "sha256"))
                                         and claim.get("applicability") == basis
                                         and ident not in blocked
                                         for ident, claim in zip(constraint_ids, constraint_claims)))
        supported = (same_axis and available is not None and method_source.get("locator")
                     and any(method_source.get(k) is not None for k in ("revision", "digest", "sha256"))
                     and claims.get(method, {}).get("applicability") == basis and travel in allowed and methods.get("status") == "AVAILABLE"
                     and method not in blocked and method in methods.get("claim_ids", [])
                     and claims.get(method, {}).get("value") and claims.get(method, {}).get("use") == "method_only"
                     and adjustment.get("direction") == verb.lower() and applicable and constraints_supported
                     and adjustment.get("one_to_one") is True and adjustment.get("compatible") is True)
        if not supported:
            options.append(dict(name=adjustment["name"], feasible=None, supported=False,
                                reason="Verify source applicability, direction, travel and interface compatibility."))
            continue
        options.append(dict(name=adjustment["name"], feasible=available >= required_change,
                            claim_ids=ids + [spec["observed"], spec["limit"]],
                            method_claim_id=method,
                            calculated_detail=f"Target adjustment {required_change} {unit}.",
                            reason=f"Available travel {available} {unit}. Required travel {required_change} {unit}."))
    if item["scope_role"] != "target":
        row["action"] = "Record the boundary condition and review the affected target."
        return row
    if not options:
        gap("applicable adjustment and travel", "method selection", "The required change is known. Its feasibility is open.")
    row["alternatives"] = options
    return row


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
