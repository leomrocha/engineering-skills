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
        for group in item.get("evidence_groups", []):
            matched = [key for key, claim in claims.items() if claim.get("evidence_group") == group]
            cited_ids.extend(matched or [f"group {group}"])
        cited_ids = list(dict.fromkeys(cited_ids))
        missing_claims = []
        for claim_id in cited_ids:
            claim = claims.get(claim_id)
            if (claim is None or claim_id in blocked or claim.get("evidence_group") in unavailable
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
            supported_ids = alternative.get("claim_ids", cited_ids)
            supported = (alternative.get("supported") is not False and bool(supported_ids)
                         and all(ident in cited_ids and ident not in missing_claims for ident in supported_ids))
            if alternative.get("feasible") is True and supported:
                feasible.append(alternative)
            else:
                rejected.append({"name": alternative.get("name"), "reason": alternative.get("reason"),
                                 "feasible": alternative.get("feasible"), "supported": supported})
        selected = item.get("selected_alternative")
        if selected and item.get("selection_policy"):
            feasible = [option for option in feasible if option["name"] == selected]
        if item.get("conflict") or item.get("owner_reserved"):
            record["conflict"] = item.get("conflict") or "The owner reserved method selection."
        elif len(feasible) == 1 and not (item.get("limit_check") and (gaps or record["verdict"] != "FAIL")):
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
        for key in ("figure", "calculations", "question", "requirement", "deviation", "consequence", "method", "interfaces", "check",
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
    if (None in (observed, limit) or spec["observed"] == spec["limit"]
            or claims[spec["observed"]]["quantity"] != claims[spec["limit"]]["quantity"] or numeric.get("status") != "AVAILABLE"
            or not allowed.issuperset(row["claim_ids"]) or item.get("conflict")):
        gap("applicable same-unit numeric evidence", item["subject"], "Cannot compare the observation.")
        return row
    delta = (observed - limit) * sign
    row.update(requirement=f"{direction.capitalize()} {limit} {unit}.",
               deviation=f"Observed {observed} {unit}.",
               evidence_status="incomplete" if gaps else "complete")
    if delta <= 0:
        row.update(verdict="PASS", action=f"Retain the measured {item['subject']}.")
        return row
    verb = "Reduce" if sign == 1 else "Increase"
    row.update(verdict="FAIL", action=f"{verb} {item['subject']} by at least {delta} {unit}.")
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
        supported = (available is not None and method_source.get("locator")
                     and any(method_source.get(k) is not None for k in ("revision", "digest", "sha256"))
                     and claims.get(method, {}).get("applicability") == basis and travel in allowed and methods.get("status") == "AVAILABLE"
                     and method not in blocked and method in methods.get("claim_ids", []) and claims.get(method, {}).get("value")
                     and adjustment.get("direction") == verb.lower() and applicable
                     and adjustment.get("one_to_one") is True and adjustment.get("compatible") is True)
        if not supported:
            options.append(dict(name=adjustment["name"], feasible=None, supported=False,
                                reason="Verify source applicability, direction, travel and interface compatibility."))
            continue
        options.append(dict(name=adjustment["name"], feasible=available >= delta,
                            claim_ids=ids + [spec["observed"], spec["limit"]],
                            reason=f"Available travel {available} {unit}. Required travel {delta} {unit}.",
                            method=f"{claims[method]['value']} Target adjustment {delta} {unit}."))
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
