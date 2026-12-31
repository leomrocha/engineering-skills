# Implementation plan for multiple pinned synonyms and full-text retrieval

**Proposition.** A caller can supply several synonyms for one evidence requirement. The launcher searches every applicable term, shows which terms found each record and identifies any work that remains. A reader can see a contradiction even when only the last page of the last alternate term contains the contrary evidence.

**Scope.** One Terra software engineer can implement and verify this change on the latest local `master`. This plan covers the required-evidence path in [the launcher](../harness/operations.py), its tests and its instructions. It leaves catalogue ranking, source permissions, host limits, installations and other Phase 1 work unchanged.

**Dependency order.** The input defines the searches. The searches define the evidence and coverage that a retry must preserve. The final check compares uninterrupted and resumed retrieval against the same source records. The review used `ad319f09` as a reference. Check the named functions on current `master` before editing. Follow the [repository instructions](../AGENTS.md) for helper recall, checkpoint, review and local commit.


## 1. **The engineer adds a regression case for missed evidence**

**What**

Create one reproducible requirement that exposes both omissions through the existing retrieval tests.

**Why**

Counting calls alone cannot establish whether the launcher found the contrary record or attributed it to the correct synonym.

**Goal**

The test identifies the missing term, source and claim when retrieval stops too early.

**Inputs**

Use [the retrieval tests](../tests/test_phase1_retrieval.py), especially `phase_lookup()`, `evidence_fixture()` and `measured_evidence()`. The current `phase_lookup()` groups responses by mode and treats one related term specially. It cannot distinguish several phrase searches by mode alone.

**How**


1. **Prepare the fixture**

   Give one requirement a primary term, an exact alias, a related term and two pinned synonyms. Give the fixture records the same claim field, scope, units and source revision. Put a supporting record under the primary term, a duplicate under the alias and a distinct applicable record under the first synonym.


2. **Place the contradiction**

   Make only the second page of the second synonym's phrase search return a contrary claim. Put an unrelated record outside the applicable scope. Include an independent requirement that can succeed throughout.


3. **Observe actual requests**

   Extend the fixture to distinguish source, kind, mode, term and offset. Record snapshot transitions and exact reads. List the expected record identities in the fixture. Expect a phrase search for each of the five distinct terms in this example, including both pages for the second synonym. Derive no expectation from the generator under test.


4. **Demonstrate the failures**

   Run the new cases against the unchanged launcher. Isolate the ignored plural field from the primary-term-only phrase search by also testing a legacy singular synonym with an alias.

**Expected output**

The test trace shows which requests and records the current launcher misses. If either case already passes on current `master`, retain that protection and skip the corresponding unnecessary change.


## 2. **The engineer accepts multiple synonyms and preserves their sources**

**What**

Extend the evidence requirement without breaking existing callers. A pin identifies the source that authorizes a synonym. The pin for a retrieved evidence record serves a different purpose.

**Why**

The launcher currently reads one `synonym` object and copies its pin into each pinned-synonym attempt.

**Goal**

Every supplied synonym contributes a valid term and its provenance or an explicit gap. No item count limits the collection.

**Inputs**

Inspect [`requirement_phases()`, `recall_required_item()`, `recall_required()` and `recover_original()`](../harness/operations.py). Use the existing singular object shape for each member of the proposed `synonyms` array.

```json
{
  "term": "drive unit",
  "synonyms": [
    {"term": "actuator", "pin": {"id": "terms", "revision": 2, "locator": "A"}},
    {"term": "drive assembly", "pin": {"id": "terms", "revision": 2, "locator": "B"}}
  ]
}
```

This example shows only the terminology fields of a synthetic requirement.

**How**


1. **Normalize once**

   Read the legacy `synonym` object first, then each `synonyms` entry in input order. Treat an absent collection or an empty array as zero additional terms. Report a malformed field with its input path. Never silently ignore a list under the wrong key.


2. **Validate each entry**

   Check the term, pin ID, revision or SHA-256 digest, and locator with the existing validation rules. Identify the invalid entry and reason. Continue valid terms and independent requirements. Keep affected coverage open until the caller supplies the missing information.


3. **Preserve each attribution**

   Associate each term with all its distinct pins. Collapse identical term–pin pairs. If two pins name the same term, retain both even when the launcher shares one search. Preserve the existing `synonym_pin` value for single-pin attempts.


4. **Carry the same input through recovery**

   Pass the normalized terms and pin associations through `recover_original()` and its alternative lookups. Keep `alias_map` for knowledge-source selection separate from `exact_aliases` for search terms.

**Expected output**

Tests cover absent, empty, singular, plural and mixed inputs, duplicate pins, two pins for one term and an invalid middle entry. Check that the last valid term still runs and that the receipt identifies each source correctly.


## 3. **The engineer searches each applicable term and qualifies the evidence**

**What**

Extend exact and full-text search scheduling while preserving the meaning of a request for a specific record.

**Why**

The current generator emits one `fts` phase for `term`. The consumer can also skip related terms or exit the loop before full-text comparison.

**Goal**

An early match cannot suppress an applicable search. A broader search cannot substitute an unrelated record for a required identity.

**Inputs**

Trace [`evidence()`, `requirement_phases()`, `recall_required_item()`, `read_provision()` and `required_result()`](../harness/operations.py). Compare [functional investigation rules](functional-evidence.md) with the named-record, bibliography and conflict cases in [the retrieval tests](../tests/test_phase1_retrieval.py).

**How**


1. **Build the term sequence**

   Keep the existing exact-ID and exact-term order. For phrase searches, enumerate the primary term, exact aliases, related terms and valid synonyms in stable order. Omit absent terms. Never infer a phrase from a record ID or bibliography ID.


2. **Apply the scope rules below**

   Review the early returns for prior evidence and pinned resources, the `compare_related` branch, the related-term skip and the full-text loop exit. Keep mandatory bibliography reads reachable.


3. **Share equivalent requests**

   Reuse the existing `shared_call()` cache for identical catalogue arguments. Keep exact and phrase modes distinct. Preserve all reasons for a query when several fields supply the same term.


4. **Qualify each hit**

   Use `read_provision()` to check the source, revision, edition and applicable conditions. Read a repeated record once per valid identity and retain its matching terms. Keep distinct records even if their text agrees. Use `required_result()` to compare applicable claims.

| Request | Proposed behavior | Verification |
|---|---|---|
| Term search or functional comparison | Search every applicable term even after an exact hit. | A late contrary claim produces `CONFLICT`. |
| No primary term | Search the supplied aliases, related terms and synonyms. | The trace includes each applicable phrase without an empty query. |
| Exact resource with a specific revision | Preserve direct retrieval and identity checks. | A similar record cannot satisfy the pinned identity. |
| Named investigation | Preserve the direct path when the exact record resolves the request. When fallback applies, search every applicable fallback term. | Exercise both a hit and a miss. Keep any required bibliography and comparison duties. |
| Discovery or original-source recovery | Follow the same terms through the existing recovery path. | A method lead alone cannot establish a missing claim. |

**Expected output**

The fixture from point 1 returns the expected distinct evidence and all term associations. Removing only the contrary claim eliminates that conflict. An out-of-scope hit contributes no claim. The trace shows no duplicate request for the same query and page.


## 4. **The engineer resumes the correct term and accounts for incomplete work**

**What**

Match continuation and completion records to the searches that the current requirement needs.

**Why**

An older receipt can say `contradiction_coverage=COMPLETE` even though the previous generator never scheduled the additional terms.

**Goal**

Retries recover eligible evidence without skipping an unfinished term, applying another term's cursor or repeating work that the receipt proves complete.

**Inputs**

Review [`prior_evidence()`, `prior_lookup_receipts()`, `recall_required_item()` and its `phase_gap()` and `settled()` helpers](../harness/operations.py). Reuse [the existing earlier-version, cursor, changed-source and three-page preparation tests](../tests/test_phase1_retrieval.py).

**How**


1. **Compare coverage before reuse**

   Revalidate prior evidence pins. Compare the current required searches with the completed attempts for the same requirement, contract and source revision. Where `prior_evidence()` carries only the old flag, carry the minimum additional evidence of which terms, modes and pins the previous run covered. If an old receipt cannot prove coverage, retain valid records and run the unproven searches.


2. **Keep pagination local to each query**

   Match method, term, source, kind, mode and other query arguments. Preserve the existing snapshot, advancing offset and revision checks. Keep the saved reply budget on continuation. Start each distinct term at its own first page.


3. **Handle interruptions independently**

   Follow stable pages for investigations. Preserve the direct caller's continuation interface. Record every incomplete term, its cause and available recovery. If several terms fail, preserve the first actionable `next_lookup` and ensure later retries still reach every other gap.


4. **Protect valid work**

   Continue independent searches after a local read failure. On a changed source, invalidate only dependent results, refresh the source before reuse and retain evidence from unaffected sources. Reject repeated pages and nonadvancing cursors without looping.


5. **Compare two runs on the same fixture**

   Interrupt one run on the second synonym, resume through normal preparation and compare it with the uninterrupted run. Repeat with two incomplete terms, a changed pin, a stale snapshot and a legacy receipt that claims complete coverage.

**Expected output**

Both successful paths produce the same record identities, provenance, claims and result. A remaining gap prevents `PASS` and `ABSENT`. A known contradiction remains `CONFLICT` with open coverage. Without a decisive conflict, incomplete evidence gives `UNKNOWN`. The independent requirement keeps its result.


## 5. **The engineer verifies the launcher and documents the contract**

**What**

Verify the complete path from a registered requirement through preparation, catalogue reads, evidence evaluation and retry.

**Why**

Generator tests alone cannot prove that the launcher retains every term or that a resumed search reaches the same conclusion.

**Goal**

Provide a reproducible result and caller instructions for both input formats.

**Inputs**

Use [retrieval tests](../tests/test_phase1_retrieval.py), [recall tests](../tests/test_phase1_recall.py), [the harness guide](harness.md), [functional evidence guidance](functional-evidence.md), [Knowledge Search](../skills/knowledge-search/SKILL.md) and the [documentation procedure](architecture/agent-guide.md#documentation-procedure).

**How**


1. **Exercise the normal entry point**

   Extend `test_same_id_prepare_resumes_real_evidence_cursor_across_three_pages()` to exercise [`prepare()`](../harness/operations.py) with two terms that share the same search mode. Verify that only the interrupted term resumes at its saved offset. Check provision IDs, pin associations, gaps and final status against the local catalogue fixture. Keep the existing singular-input, scope, permission, duplicate-page and bibliography cases.


2. **Update affected instructions**

   Show singular and plural examples, the mixed-input rule, missing-pin handling and recovery. Replace the single full-text fallback description where the new comparison rules apply. If skill text changes, run `uv run --offline --no-sync python -B scripts/package.py sections` before the section map check.


3. **Run the focused checks**

   Use the commands below from the repository root with isolated test state and the shared project environment. Run each check once per relevant file state. Compare actual catalogue calls with distinct required queries and pages. Explain retries separately from redundant calls.


4. **Review and commit**

   Keep the commands, revision, failures and results under `tmp/`. Check the staged changes against this plan. Commit only the verified retrieval changes, tests and affected guidance locally.

```sh
uv run --offline --no-sync python -B -m unittest discover -s tests -p test_phase1_retrieval.py
uv run --offline --no-sync python -B -m unittest discover -s tests -p test_phase1_recall.py -k inventory_continuation
uv run --offline --no-sync python -B -m unittest discover -s tests -p test_phase1_context.py -k section_map
git diff --cached --check
```

**Expected output**

The verification record names the cases that ran and any gaps. Report the local commit hash and subject separately from test results. A missing term, lost pin, skipped contradiction, false completion or incorrect resume means the fix remains incomplete.
