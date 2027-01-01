---
layout: default
title: Save and recall project evidence
---

# Save and recall project evidence

[Engineering Skills](https://leomrocha.github.io/engineering-skills/) › [Memory and knowledge](https://github.com/leomrocha/engineering-skills/blob/master/DOCUMENTATION.md#memory-and-knowledge)

## Diagnose and fill a knowledge gap

Start with `eng_sk /eng_sk_knowledge gaps`. Read `stats` for counts or `report` for causes, search attempts, continuation and coverage. The project keeps its private acquisition ledger separate from the catalogue. A recorded question can have a verified answer. A search attempt can lack a diagnostic record if its permissions differ.

Pass one JSON request on standard input to `eng_sk control '/eng_sk_knowledge investigate' --record`. The bound launcher also accepts `/eng_sk_knowledge investigate --record`. Use the same input form with each action below.

| Action | Caller effect |
|---|---|
| `investigate` | Check existing evidence. Save a diagnostic or queue a need only with permission. Start no external search. |
| `search` | Request one authorized page. Return coverage and continuation. A supplied passage or a matching verified local answer avoids dispatch. |
| `improve` | Attempt one pass through eligible steps. Never start a DreamOn loop. |
| `integrate` | Check exact staged digests against the owner’s review before private ingestion and indexing. |
| `verify` | Compare the indexed answer to the original question and the independent expected claim. Make no writes. |

This example describes a fictional rating. Replace the evidence with actual checks.

```json
{
  "discipline": "electrical", "kb": "ratings", "target": "specification",
  "requirement": "equipment rating", "question": "What power?",
  "revision": 1, "conditions": {}, "sources": ["publisher"],
  "expected_claim": "5 mW",
  "evidence": {
    "checked": ["project", "kb", "procedures", "sources"],
    "checks": {"inventory":"pass","access":"pass","configuration":"pass",
               "integration":"pass","selection":"pass","content":"missing"}
  }
}
```

Name additional required checks in `evidence.applicable`. Supply the actual `evidence.gaps` and `evidence.recovery` replies when available. Resolve partial results first. For irrelevant candidates use `evidence.review` with the returned review ID and one decision per candidate in order. Each decision names its ID, result `irrelevant`, reason and evidence. A failed operation does not establish missing knowledge.

### Project access and costs

The local owner controls `acquisition.json` beside the private journal under `Store.base`. Use an owner-only file and directory. Read the project identifier from the settings in `stats`. Without a settings file the program proposes questions in `ask` mode and permits no writes or external calls. Request JSON cannot grant access. The [policy resolver](../harness/acquisition_policy.py) accepts the following settings.

| Setting | Meaning |
|---|---|
| `project`, `sources` | Exact project identifier and permitted source IDs. |
| `mode` | `off` excludes acquisition. `ask` requires acceptance for search. `manual` waits for an explicit launch. `dreamon` queues investigation for the proposal stage. `on-demand` handles a current task. |
| `effects` | Set each of `diagnose`, `queue`, `search`, `stage`, `ingest`, `index`, `authority` and `procedure` to `off`, `ask` or `auto`. Missing permissions default to off. Diagnostic recording has separate permission even with acquisition off. |
| `approvals`, `refusals` | Map the request key to effect names. An explicit refusal overrides approval. A changed scope requires a new key. Keep earlier decisions. |
| `external`, `network`, `limits` | Search needs both switches and bounds for seconds, calls, tokens and cost in the project currency. The worker must enforce remaining limits during a call. |
| `disciplines`, `kbs` | Narrow grants by discipline or collection. A denial takes priority. |
| `provided`, `reviewed`, `promote` | Map the key to supplied candidates, reviewed candidate digests or one private promotion class (`authority` or `procedure`). |

A candidate needs `source`, `edition`, `locator`, `original`, a literal `claim`, `rights`, `question` and `requirement`. Supply candidates in `candidates` or through the owner's `provided` map. Preserve `opposing` evidence and `derivation` separately. The stage response gives candidate IDs. The [private store](../harness/acquisition_store.py) checks validity and supersession before indexing. A missing review or permission preserves prior evidence. Private promotion does not publish to production, install a rule or execute source text.

The host binds an authorized agent through [the acquisition service](../harness/acquisition.py) with `worker(adapter)`. The adapter takes the permitted question scope, continuation cursor and remaining limits. It returns candidates, completion, the next cursor for partial coverage, tokens and cost. The host checks agent, network, privacy and licensing permissions before binding. The standalone CLI reports `missing_adapter` without a worker. An uncertain dispatch requires reconciliation. Never retry by changing the question key. At the end of the revision-bound procedure search, the reader checks the owner's `method_needs` map by the digest of the goal, conditions and base catalogue revision. Unrelated lexical matches do not satisfy the exact binding. A read-only procedure lookup checks the private index and starts no acquisition.

## Check journal coverage and memory use

Run `eng_sk /eng_sk_memory stats` in the project terminal for counts. Run `eng_sk /eng_sk_memory report` for the underlying traces. Both commands read local evidence. The prompt hook keeps private results in the terminal. The reader counts direct journal records for the current session separately from managed operations. Project collector receipts show requests, completions, failures and missing acknowledgments. A missing acknowledgment can arrive later. The host can omit the final reply. An explicit transcript check requires an authorized local transcript.

A journal record describes work that the caller reports. A capture event records submission. A collector cursor shows processing progress. DreamOn consolidation links failure evidence. Ordinary success needs no failure finding. A later reference cannot prove application. Read the decision and its check evidence before counting correct reuse. Read timing sums observed call durations in seconds. Overlap prevents interpreting that sum as task elapsed time.

The command leaves direct task coverage unknown without an independent inventory. A coordinator can pass `inventory` to [the session reader](../harness/memory_report.py) as rows containing the full journal `id`, positive `revision` and source `commit`. Mark exclusions with `eligible: false`. Use a single observation window with one expected revision per task. The reader counts exact matches once and separates conflicting expectations, absent records and mismatched commits. A qualifying submission names the object, goal, result, check outcome and a decision with its reason. This checks documentation coverage only. Project milestone links show revision overlap only.

For direct work, record a duty with `kind` equal to `memory`, the prior `source` journal ID, its `revision` and what the decision `requires`. In the matching observation give that revision, the recall event ID in `query`, `status` equal to `observed`, `retrieved` equal to true, a Boolean `used`, the `reason` and an `evidence` locator. Record the decision separately with its reason. The reader checks the order of the source submission, query and decision, and the query’s reference to the source. It counts reported use or rejection separately from independent verification. Missing or conflicting links keep the observation open.

## Reopen a logbook entry

A sealed segment uses its verified gzip archive. If the archive fails verification, the entry reader checks the plain copy against the committed cursor and returns any fallback details in `diagnostics`. When neither copy passes verification, restore a verified copy before reopening the affected entry. Preserve the affected files for inspection.

1. **Save the observation.** Start with an initialized private project logbook. Ask the assistant to append a test record for the bore. Include the drawing revision, both diameter limits, the measured diameter and the comparison result. [Logbook setup and append example](https://github.com/leomrocha/engineering-skills/blob/master/skills/verified-improvement/SKILL.md#project-local-log-for-skill-development)
2. **Keep the reference.** The logbook gives each entry a segment and ordinal. Keep both numbers with the inspection record.
3. **Read the original.** From the package root, run `uv run python -B skills/verified-improvement/logbook.py project-log original 1:1`. Substitute the project logbook path and entry reference for the example values. Check the drawing revision before using the measurement again.

## Resume a launcher task

1. **Select the task.** In a project with the runtime configured, use the request ID from the launcher receipt. Without the ID, name the object: `eng_sk recall "Bay 04"` lists the earlier tasks, the reason of each match and the open issues. Another letter case, a spelling error or another operation still finds the task. Read `context` first: it gives the goal, the exclusions, the instructions, the decisions with their reasons, the failures with each different cause, the counterexamples, the unfinished tasks, the valid earlier work, the changed sources and the gaps. Run the command in `next` for more results. In a new or a compacted session, run `eng_sk recall` without a text to list each recorded task. The list gives no permission to resume one. [Recover the work of an earlier session](harness.md#recover-the-work-of-an-earlier-session) Add `--source all` to search the documents, functions, procedures, preferences and knowledge collections too. [Find earlier work by its object](harness.md#find-earlier-work-by-its-object)
2. **Read the prior evidence.** Run `eng_sk status REQUEST_ID --detail task`. Task status follows links among that request’s records and reports candidates for reuse. An exact logbook entry lookup uses the segment and ordinal instead. Run `eng_sk status REQUEST_ID --detail decisions` for each decision behind the request, its reason and its sources.
3. **Inspect an affected result.** If the drawing limits change, inspect the diameter comparison again. The launcher can identify dependent stages when the records contain those links. It reports uncertainty when the evidence cannot establish reuse. [Task status and scoped recall](https://github.com/leomrocha/engineering-skills/blob/master/docs/harness.md#read-task-status-and-scoped-recall)

## Record work outside the launcher

1. **Send the record.** After direct work, send one JSON object with the object, the goal, the result, the checks and the failures with their causes to `eng_sk record`. Leave out each value that you do not know: the reply names it in `missing`. [Fields and example](harness.md#record-work-outside-the-launcher)
2. **Find it again.** `eng_sk recall "Harbor gate winch"` gives the record in `context.reported_work` and its causes in `context.failures`. The start text of a session names it too.
3. **Check it before use.** The status is `REPORTED`: the launcher confirmed nothing. Read the named files and the commit, and run the check again before you use the result.
4. **Replace a result.** After new work with another result, send a new record with `replaces` and the ID of the earlier one. Both records stay. The recall gives the later one first and marks the earlier one with `replaced_by`. To correct one record, send the changed fields with the same `id`.
5. **Use repeated work.** Give the steps of the work in `steps`. `eng_sk workflow-usage` then gives `proposals`: a rule from a cause that returns, a script from equal commands, or a procedure from equal steps. Answer one with a record whose `id` is `proposal-` and the ID of the proposal. [Proposals](harness.md#answer-a-proposal-from-repeated-work)

To find a repeated defect, run `logbook.py project-log compact` and then `logbook.py project-log groups`. The reply gives each cause with its count, its first and last date, its present state and the references of the original entries.

A logbook entry is an observation in a separate private folder, and a reader finds it by its segment and ordinal. A record of `eng_sk record` stands in the project journal beside the launcher tasks, and the recall finds it by its object.

## Find and apply a knowledge-base checklist

1. **Select the source.** Ask Knowledge Search for the NASA verification preparation checklist, resource `R-SEH-VERIFY-READY`, revision 1, snapshot `nasa-base-03`.
2. **Supply the observations.** In the example, article `unit A` is available and the plan reference is `VP-9/3`. Ask the skill to evaluate product verification preparation with those facts.
3. **Read the result.** The example returns `UNKNOWN` at `procedure_approved`. Obtain the procedure approval record before concluding that the article is ready. [Knowledge Search procedure](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md)


## Publish and reselect a reviewed method

The owner can add a `method_publications` entry in private acquisition policy for the exact acquisition request key. Use the independent review and `authority` effect for the publication. `reviewed` must include the candidate digest and `promote` must grant `authority` for the same key. The entry supplies:

- `binding_digest` for the exact owner `method_needs` record, and `candidate` for the reviewed private evidence.
- `source_revision` as the digest of the source edition ID, locator, original stored statement, statement scope and statement limits, in that order. The staged candidate preserves the original statement and supplies `source_scope` and `source_limits` from the exact citation.
- `path` for the project-relative authoritative database and `writer` as `engineering-in-place` for the active Engineering database or `reviewed-resource` for a compatible separately owned resource database. The request names the same KB alias in `kb` and `target`.
- `resource` as the exact reviewed protocol or checklist JSON record and `review` with the existing common resource review fields. The resource's `details.method_applicability` is a JSON string containing `premise`, `conditions` and `exclusions`. The staged candidate supplies the same object in `method_applicability`. The `premise` quotes the cited source and includes the resource's stated scope. This publication path requires the exact source statement scope to match the resource scope. `conditions` contains the exact required values including `scope` equal to the resource scope. Each entry in `exclusions` maps a set of values that together exclude the method. An empty exclusion list records no exclusions in this review. The reviewer checks that the structured conditions and exclusions follow from that source. Question conditions supply the facts to check. A missing fact or an applicable exclusion blocks publication.
- The writer derives the snapshot identity from the approved binding, candidate, source revision, target and exact resource. The input digest covers the canonical resource JSON followed by one newline. The base digest and parent snapshot refer to the current target.

A reviewed `improve` or explicit `integrate` first verifies private index readback. The writer checks target compatibility, source, permission and database integrity, then commits the method with its owner receipt. A retry checks the existing receipt before writing. A withdrawn binding withholds delivery. `verify` reports private index readback only.

After publication, the original read-only procedure search independently reopens the verified private candidate and the owner’s sealed method. It checks the original scope, premise, conditions, exclusions, stored steps, source revision and current permission. The service records the procedure reader's use of evidence with a private receipt scoped to the requesting session. The owner’s engineering decision remains a separate observation. If recording fails after publication, repeat the same request to reconcile against the owner's receipt and record the missing delivery. A publication receipt can coexist with a blocked selection. The owner can withdraw the method binding to hide that selection while retaining publication provenance. Earlier records that lack reviewed applicability need an applicable reviewed resource and candidate before the procedure reader can select them. A separate permission governs executing or changing a procedure.

## Expand a scoped prompt interpretation

Open the exact `expand` arguments with `eng_sk_recall`, or use `eng_sk recall --operation-version 1 --continuation HANDLE`. Follow the returned `next` values to complete the same interpretation. Choose a group with `--group NAME`, one record with `--record ID` or a selected batch by repeating `--records ID`. The action service accepts the same selection as `group`, `record` or `records`. Use `--detail titles` or `detail: titles` to read pinned titles and IDs without opening excerpts. The reply names delivered IDs, the size of the selected population and any remaining page. Titles-only responses count omitted excerpts separately. An unavailable scope supplies no record count.

The initial native hook has no limit of bytes or references when the local host supplies none. The shape of the request then selects the first reply (see [docs/harness.md](harness.md)). The validated native event can specify `context_bytes` or `references` through `host_capabilities`. Larger supported initial replies may carry more of the complete interpretation. The compact response reserves goal and task identities and applicable restrictions before optional detail. Read an exact continuation before a dependent effect when the compact response requires it. Titles, a batch or a single group do not establish full resolution. A checked current task receipt connects this restriction to the exact dependent request. A named refusal continues to hold its effect after disclosure. A confirmed task can retain an opaque hold identity and exact request digest in private state if its volatile continuation is lost. No prompt bytes enter that hold. Independent permitted reads still use their own scope.

The continuation binds the principal, project and session to the applicable goal and source revisions and current policy. An unrelated journal edit does not retire it. A changed relevant input, expiry, a new real prompt or withdrawal of the current policy requires a new interpretation. Synthetic replay, inspection and simulation neither retire the live interpretation nor save a replacement. On supported local hosts, capture-off transfer uses an owner-only verified volatile filesystem shared by the fresh receiver processes. If the receiver cannot reopen that exact state, it reports `UNAVAILABLE`. It does not write prompt bytes to the durable journal.
