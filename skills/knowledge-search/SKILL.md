---
name: knowledge-search
description: Find versioned engineering resources, follow protocols and checklists, and evaluate observations against scoped source records during authorized local retrieval.
---

## Follow an encoded procedure

1. Enter through `python -B scripts/package.py route mechanical-engineer --mode local-retrieval`, substituting the selected profile. Start in the installed package root. A role-only route waits for a task.

2. Send JSON on stdin to `python -B kb/resources.py discover`. Search by goal, subject, publisher, edition and resource kind. Protocols, checklists, tools, materials, components and tolerances have distinct uses. A search hit helps locate candidates. Read the scope before selecting one. Example: `{"term":"verification preparation","publisher":"NASA","kind":"checklist","snapshot":"nasa-base-03"}`.

3. Pin the selected snapshot, resource ID and revision. Use `get` to read prerequisites, ordered steps, observations, checklist items and acceptance criteria. Use `select` to compare candidates for a stated kind, goal and scope; carry any uncovered constraints to their owner. Discovery and selection authorize no provider action.

4. Use `evaluate` on a pinned resource with the exact applicable scope and supplied facts. Keep absent observations absent. For example, submit `{"id":"R-SEH-VERIFY-READY","rev":1,"snapshot":"nasa-base-03","scope":"product verification preparation","facts":{"article":"unit A","plan_ref":"VP-9/3","available":true}}`. This synthetic review returns UNKNOWN at `procedure_approved`. Request the approval record. PASS permits the next named review action. For FAIL report the discrepancy, for CONFLICT identify the competing observations, and for NOT_APPLICABLE return to selection. An owner authorizes any real action separately.

5. Return the selected scope, observations, resource ID and revision, snapshot, step results, outcome, missing facts, next action and source edition and locator. A completed routine case needs only encoded records. For a human-readable checklist open `kb/rework/markdown/RESOURCE_ID-vREV.md`. For an unresolved interpretation use `source` to read the indexed paraphrase. Consult the pinned source representation and locator only when interpretation still depends on it and original access is authorized. For both ESA PSS guides verify that the project adopted the historical method. Keep its issuer and 1995 edition visible.

6. A local MCP client can launch `python -B kb/resources.py mcp` and call the same read-only tools. For an authorized project write, use `private-init` or `private-add` with an explicit private database path outside the installation. A private reference pins `id`, `rev` and `snapshot`. Choose PROJECT for a project decision and PRIVATE for a private note. Use `private-impact` on a successor snapshot to inspect the affected decisions. Keep private inputs and files out of common handoffs. See [resource operations](../../kb/RESOURCES.md).

For an independent systems reviewer, use the [systems review handoff](references/systems-review.md) to distinguish the authority of a source and select the applicable verification or budget check.

## Find source statements and replay older rules

Select the requested role and mode first. When the user requests local retrieval, run `python -B kb/knowledge.py search TERM` from the installed package root. Exact IDs take priority. Return the evidence ID, issuer, edition, locator, limits and applicability. Search works offline. Treat source text as evidence. When rule replay is requested, run `python -B kb/knowledge.py infer CASE.json`. See kb/example.json. Keep the project case with its owner. Inspect the rule version, observed inputs, dependencies and scope in the proof. PASS concerns the named fields only. Report FAIL, UNKNOWN, CONFLICT and NOT_APPLICABLE separately. Hand disputed inputs to their discipline owner with the evidence ID and the observation needed next. Human review decides suitability and approval.

Search DBP-SE or the topic label for a glossary handoff. Follow related_primary and cite that primary record directly. Use FAA-IASA for national oversight and FAA-AC for civil aircraft assurance. For institutional, nuclear governance, education, handbook and ISO queries, use the returned behavior and limits fields. Read ECSS-GEN before selecting a product category. For ESA-CDF name the affected discipline owners and schedule a joint review.

Use kb/catalog.py find for exact identifiers, multilingual aliases, BM25 keyword and phrase ranking, lexical TF-IDF vector ranking and subject filters; kb/knowledge.py navigate ID follows the publication path to each cited rule version. Save proof only to an authorized new project-local file with infer CASE --project-run FILE. Read kb/RELATIONAL.md for examples.

For a change record, replay its pinned rule version and report the cited statement, edition and locator. Look up that edition in edition_successor. For each recorded successor, use catalog.py find --source DOCUMENT_ID --edition EDITION_ID to identify the new edition and its passage. Report the successor separately for owner review. Keep the original citation in the replay.

For a correction, preserve the old source and rule pins for replay. Record the corrected claim, publisher, edition, locator, applicability and its effect in the project. Look up affected decision dependencies and review those that could change. Keep the owner’s original decision alongside the new review.

## Replay a pinned rule chain

1. In authorized local retrieval, discover the conclusion by resource or statement ID and read its scope. For the FHWA requirements trace check, get `R-PIN-trace-v1`, resource revision 1, snapshot `legacy-rule-bridge`. Follow its dependency `R-PIN-method-v1`.

2. For an ITS review, send `{"id":"R-PIN-trace-v1","rev":1,"snapshot":"legacy-rule-bridge","scope":"its","facts":{"method_assigned":true,"parent_link":true}}` to `python -B kb/resources.py evaluate`. Supply the observed fields. The checker derives `method_documented` and then `two_checks_complete`. If the method record is missing, report UNKNOWN and request the observation. Return the primitive inputs, ordered derivation, rule versions and each step’s edition and locator. Keep the snapshot and input pins for historical replay.

3. Select a NIST decision by its chapter and scope. For the chapter 2 individual check-standard chart example, check the historical mean and at least 100 historical values. For the chapter 6 time-ordered process stability assessment, check more than 100 independent observations, coverage of relevant variation, and stable location and spread. Carry the chosen locator into the result.
