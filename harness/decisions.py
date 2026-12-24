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
