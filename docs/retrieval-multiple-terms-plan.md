# Implementation plan for multiple synonyms and full-text retrieval

**Proposition.** A caller can supply several synonyms for one evidence requirement. The launcher searches every applicable term, shows which terms found each record and identifies any work that remains. A reader can see a contradiction even when only the last page of the last alternate term contains the contrary evidence.

**Scope.** One Terra software engineer can implement and verify this change on the latest local `master`. This plan covers the required-evidence path in [the launcher](../harness/operations.py), its tests and its instructions. It leaves catalogue ranking, source permissions, host limits, installations and other Phase 1 work unchanged.

**Dependency order.** The input defines the searches. The searches define the evidence and coverage that a retry must preserve. The final check compares uninterrupted and resumed retrieval against the same source records. The review used `08750b86` as a reference. Check the named functions on current `master` before editing. Follow the [repository instructions](../AGENTS.md) for helper recall, checkpoint, review and local commit.


## 1. **The engineer adds a regression case for missed evidence**

**What**

Create one reproducible requirement that exposes both omissions through the existing retrieval tests.

**Why**

Counting calls alone cannot establish whether the launcher found the contrary record or attributed it to the correct synonym.

**Goal**

The test identifies the missing term, source and claim when retrieval stops too early.

**Inputs**

1. **Request trace** — Extend `phase_lookup()` in [the retrieval tests](../tests/test_functional_retrieval.py) to distinguish terms within one search mode.


2. **Catalogue records** — Use `evidence_fixture()` and `measured_evidence()` from the same file for source identities, claims and actual reads.

**How**


1. **Prepare the fixture**

   Give one requirement a primary term, an exact alias, a related term and two synonyms, one with a source and one without. Give the fixture records the same claim field, scope, units and source revision. Put a supporting record under the primary term, a duplicate under the alias and a distinct applicable record under the first synonym.


2. **Place the contradiction**

   Make only the second page of the second synonym's phrase search return a contrary claim. Put an unrelated record outside the applicable scope. Include an independent requirement that can succeed throughout.


3. **Observe actual requests**

   Extend the fixture to distinguish source, kind, mode, term and offset. Record snapshot transitions and exact reads. List the expected record identities in the fixture. Expect a phrase search for each of the five distinct terms in this example, including both pages for the second synonym. Derive no expectation from the generator under test.


4. **Demonstrate the failures**

   Run the new cases against the unchanged launcher. Test plural input separately from the legacy singular form. Define three metadata variants for the same terms: complete, partial and absent synonym source details. Repeat the same query across these variants. Capture any loss of earlier attempts or records when the launcher encounters missing metadata.


5. **Exercise different collection sizes**

   Extend `test_related_terms_limit_and_duplicate_searches()` once with synonym collections of 0, 1, 2 and 201 distinct terms. Compare the entire input set with the actual searches. Put the only contrary claim under the final term. Require phrase searches for `warm`, `cold` and `hot` exactly once each. These counts define examples only.

**Expected output**

1. **Search trace** — Record each missing term, page and record. Preserve any behaviour that already passes on current `master`.


2. **Metadata comparison** — Expect identical queries, evidence and conclusions across all three metadata variants. Only the source attribution and missing-field notices may differ.


## 2. **The engineer accepts multiple synonyms with optional source details**

**What**

A synonym supplies text for a search. Its optional `pin` records where the wording came from. A retrieved record has its own identity and evidence checks. A match on wording alone cannot establish equivalence or support a conclusion.

**Why**

`requirement_phases()` currently reads `synonym["pin"]` before it searches the term. A missing key can cause `recall_required()` to replace earlier results with empty lists.

**Goal**

Search every usable synonym regardless of source metadata. Preserve available fields without inventing values. Apply no count ceiling.

**Inputs**

1. **Launcher code** — Inspect [`requirement_phases()`, `recall_required_item()`, `recall_required()` and `recover_original()`](../harness/operations.py) for validation, attribution and retry paths.


2. **Input contract** — Accept the legacy `synonym` object and a `synonyms` array of objects. Only `term` supplies the text for each search. All `pin` fields remain optional.

```json
{
  "term": "drive unit",
  "synonym": {"term": "actuator", "pin": {"id": "terms", "revision": 2, "locator": "A"}},
  "synonyms": [
    {"term": "drive assembly", "pin": {"id": "glossary"}},
    {"term": "drive module"}
  ]
}
```

This example shows only the terminology fields of a synthetic requirement.

**How**


1. **Normalize once**

   Read the legacy `synonym` object first, then each `synonyms` entry in input order. Treat an absent collection or an empty array as zero additional terms. Report a malformed field with its input path. Never silently ignore a list under the wrong key.


2. **Separate invalid terms from missing metadata**

   If an entry lacks usable text, report its input path and reason, keep earlier results and continue later terms and independent requirements. Mark only the affected search incomplete. For usable text, read `pin` safely. Return each available `id`, `revision`, `sha256` and `locator`. Leave absent fields empty and list them separately from search gaps. Identify malformed metadata without dropping the term or treating it as proof. Never infer additional synonyms.


3. **Preserve each attribution**

   Group identical terms in first-seen order. Keep distinct source objects intact, including partial ones. Never combine unrelated partial objects into a fabricated citation. Return `synonym_pins` as an ordered array of distinct source objects for the term, or `[]` when none exist. Preserve the legacy `synonym_pin` object for a single source. Keep the existing `pinned-synonym` method label for legacy complete pins. For an unpinned term use `synonym`. Match both labels as one search method when comparing saved queries.


4. **Carry the same input through recovery**

   Carry the term list and its optional source associations through `recover_original()` and all alternate lookups. Keep `alias_map` for knowledge-source selection separate from `exact_aliases` for search terms.

**Expected output**

1. **Compatibility** — Check absent, empty, singular, plural and mixed inputs. Verify the legacy receipt, duplicate sources, two sources for one term and empty source fields.


2. **Isolation** — Place an unusable term between valid terms. Check that the receipt identifies the entry and preserves the earlier evidence, the final search and the independent result. Use the three metadata variants defined in point 1 and require complete search coverage when all reads succeed.


## 3. **The engineer searches each applicable term and qualifies the evidence**

**What**

Extend exact and full-text search scheduling while preserving the meaning of a request for a specific record.

**Why**

The current generator emits one `fts` phase for `term`. The consumer can also skip related terms or exit the loop before full-text comparison.

**Goal**

An early match cannot suppress an applicable search. A broader search cannot substitute an unrelated record for a required identity.

**Inputs**

1. **Search and evidence code** — Trace [the launcher](../harness/operations.py) from `evidence()` through `requirement_phases()`, `recall_required_item()`, `read_provision()` and `required_result()`.


2. **Scope and cases** — Compare [functional investigation rules](functional-evidence.md) with the named-record, bibliography and conflict cases in [the retrieval tests](../tests/test_functional_retrieval.py).

**How**


1. **Build the term sequence**

   Keep the existing exact-ID and exact-term order. For phrase searches, enumerate the primary term, exact aliases, related terms and synonyms with usable text in stable order. Omit absent terms. Never infer a phrase from a record ID or bibliography ID.


2. **Apply the request scope before scheduling searches**

   Use the request type and explicit scope to select the applicable terms. Preserve direct identity lookups in the cases in the table. Remove the `compare_related` exit and related-term skip wherever they suppress required comparisons. Keep mandatory bibliography reads reachable. Do not expand source access, invent terms or change catalogue ranking.


3. **Share equivalent requests**

   Reuse the existing `shared_call()` cache for identical catalogue arguments. Keep exact and phrase modes distinct. Preserve all reasons for a query when several fields supply the same term.


4. **Qualify each hit**

   Extend the existing per-requirement `seen` tracking at `recall_required_item()` to associate each record identity with its read outcome and attribution. Before skipping a duplicate read, append any new term, mode and source associations to `matched_terms` on the existing record. Keep failed reads recoverable and exclude inapplicable hits. Preserve distinct revisions. Keep `read_provision()` checks for source, revision, edition and applicable conditions. Use `required_result()` to compare applicable claims independently of synonym metadata.

| Request | Proposed behavior | Verification |
|---|---|---|
| Term search or functional comparison | Search every applicable term even after an exact hit. | A late contrary claim produces `CONFLICT`. |
| No primary term | Search the supplied aliases, related terms and synonyms. | The trace includes each applicable phrase without an empty query. |
| Exact resource with a specific revision | Preserve direct retrieval and identity checks. | A similar record cannot satisfy the pinned identity. |
| Named investigation | Preserve the direct path when the exact record resolves the request. When fallback applies, search every applicable fallback term. | Exercise both a hit and a miss. Keep any required bibliography and comparison duties. |
| Discovery or original-source recovery | Follow the same terms through the existing recovery path. | A method lead alone cannot establish a missing claim. |

**Expected output**

1. **Attribution** — Check that an alias and a synonym finding the same record produce one evidence read and both associations. Check distinct revisions separately.


2. **Conclusion** — Verify that the final page produces `CONFLICT`, that removing only the contrary claim eliminates that conflict and that an out-of-scope hit contributes no claim.


## 4. **The engineer resumes the correct term and accounts for incomplete work**

**What**

Match continuation and completion records to the searches that the current requirement needs.

**Why**

An older receipt can say `contradiction_coverage=COMPLETE` even though the previous generator never scheduled the additional terms.

**Goal**

Retries recover eligible evidence without skipping an unfinished term, applying another term's cursor or repeating work that the receipt proves complete.

**Inputs**

1. **Saved search state** — Review [`prior_evidence()`, `prior_lookup_receipts()`, `recall_required_item()`, `phase_gap()` and `settled()`](../harness/operations.py).


2. **Recovery cases** — Reuse [the earlier-version, cursor, changed-source and three-page preparation tests](../tests/test_functional_retrieval.py).

**How**


1. **Compare coverage before reuse**

   Revalidate prior evidence pins. Compare the current required searches with the completed attempts for the same requirement, contract and source revision. Where `prior_evidence()` carries only the old flag, carry the minimum additional evidence of which terms, modes and evidence pins the previous run covered. If an old receipt cannot prove coverage, retain valid records only after the existing validation permits their reuse, and run the unproven searches. Refresh synonym attribution separately. Reuse an identical authorized query without another catalogue read only when the current request and the prior result pass authorization, source revision, receipt integrity and evidence validation. Query identity alone never establishes trust in a changed job.


2. **Keep pagination local to each query**

   Inspect `digest(contract)` in `prepare()`, retry validation and `prior_lookup_receipts()` together. Preserve the full contract digest and all existing changed-contract safeguards: project, actor, session, revision, receipt digest, fingerprint, authorization and evidence validation. For an attribution-only contract change, establish current authorization and validate the prior receipt and source evidence before reusing an identical query result; otherwise perform the required lookup. Do not treat the changed job as the previous job or bypass retry validation. Match method, term, source, kind, mode and other query arguments. Preserve the existing snapshot, advancing offset and revision checks. Keep the saved reply budget on continuation. Start each distinct term at its own first page.


3. **Handle interruptions independently**

   Follow stable pages for investigations. Store each incomplete query with its arguments, snapshot, source revision, cause and recovery in `phases_incomplete`. Preserve the existing `next_lookup` field for the first actionable retry. Extend the existing continuation mechanism to multiple gaps. On resume, match each saved query to the current schedule and retry each actionable gap in order. Keep an unresolved gap while advancing to the next independent query. Recompute `next_lookup` from the remaining gaps. Never retry an unchanged failure in a loop.


4. **Protect valid work**

   Continue independent searches after a local read failure. On a changed source, invalidate only dependent results, refresh the source before reuse and retain evidence from unaffected sources. Reject repeated pages and nonadvancing cursors without looping.


5. **Specify recovery comparisons**

   Use the single parameterized normal-entry-point test in point 5 to compare uninterrupted and resumed retrieval for one and two incomplete terms, a changed evidence pin, a metadata-only change, a stale snapshot and a legacy receipt that claims complete coverage.

**Expected output**

1. **Equivalent results** — Compare record identities, matching terms, source details, claims and status across uninterrupted and resumed searches. Confirm that one persistent failure cannot suppress recovery of another term.


2. **Status rules** — A missing required search or evidence read prevents `PASS` and `ABSENT`. Keep a known contradiction as `CONFLICT` with open coverage. Otherwise report `UNKNOWN` for insufficient evidence. Missing optional synonym metadata alone changes none of these results. Preserve independent conclusions.


## 5. **The engineer verifies the launcher and documents the contract**

**What**

Verify the complete path from a registered requirement through preparation, catalogue reads, evidence evaluation and retry.

**Why**

Generator tests alone cannot prove that the launcher retains every term or that a resumed search reaches the same conclusion.

**Goal**

Provide a reproducible result and caller instructions for both input formats.

**Inputs**

1. **Functional tests** — Use [retrieval](../tests/test_functional_retrieval.py) tests. Use the [section map](../tests/test_functional_context.py) check only when indexed skill text changes. Run an inventory test only if inventory changes.


2. **Caller and maintenance guidance** — Check the [harness guide](harness.md), [functional evidence guidance](functional-evidence.md), [Knowledge Search](../skills/knowledge-search/SKILL.md) and [documentation procedure](architecture/agent-guide.md#documentation-procedure).

**How**


1. **Exercise the normal entry point**

   Extend `test_same_id_prepare_resumes_real_evidence_cursor_across_three_pages()` as one parameterized test using its existing fixtures and [`prepare()`](../harness/operations.py). Compare uninterrupted and resumed runs for the cases in point 4, including two terms sharing a search mode and two incomplete terms. Verify that each interrupted term resumes at its own saved offset. Compare provision IDs, pin associations, claims, gaps and final status. Verify authorization, changed contract, receipt integrity, revision and evidence validation before reuse. Keep the existing singular-input, scope, permission, duplicate-page and bibliography cases.


2. **Replace obsolete regression expectations**

   In `test_a_phase_that_did_not_run_has_a_name_and_a_reason()`, replace the expectation of a skipped applicable term and `PASS` with assertions for actual searches and complete coverage. Preserve a separate case for a real interruption and its reason. Update the exact method sequences in `test_real_evidence_consumer_exact_authored_synonym_and_fts()` for applicable terms. Retain the single-source attribution check and direct identity exceptions.


3. **Update affected instructions**

   Show singular and plural examples, the mixed-input rule, empty and partial source fields, unusable terms, record attribution and recovery. Replace the single full-text fallback description where the new comparison rules apply. Only if indexed skill text changes, run `uv run --offline --no-sync python -B scripts/package.py sections` and the section map check.


4. **Run the focused checks**

   Use the commands below from the repository root with isolated test state and the shared project environment. Before the fix, run only the targeted new cases that demonstrate the failures. On the final file state, run the affected retrieval suite once. Record each command, result and evidence path under `tmp/`; avoid redundant runs. Compare actual catalogue calls with distinct required queries and pages. Explain retries separately from redundant calls. Exclude benchmarks, installations and unrelated suites.


5. **Review and commit**

   Keep the commands, revision, failures and results under `tmp/`. Check the staged changes against this plan. Commit only the verified retrieval changes, tests and affected guidance locally.

```sh
uv run --offline --no-sync python -B -m unittest discover -s tests -p test_functional_retrieval.py
git diff --cached --check
```

**Expected output**

The verification record names the cases that ran and any gaps. Report the local commit hash and subject separately from test results. A missing term, lost pin, skipped contradiction, false completion or incorrect resume means the fix remains incomplete.
