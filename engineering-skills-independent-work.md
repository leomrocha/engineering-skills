# Engineering Skills | Independent work on the second computer

**Proposed assignment for the receiving coordinator.** Work in the Engineering Skills source checkout only. The software engineering knowledge base build has its own owner and continues under its existing instructions. This assignment concerns the reusable software for reasoning, knowledge retrieval and source processing. It can start before that build finishes.

**Transfer policy.** The owner alone decides whether, when and how to transfer any work. No synchronization, scheduled jobs, remote Git operations, transfers, version reconciliation between machines or shared working directory. Work from the local checkout. Finish with local commits and a local handoff. No external accounts, downloads, installations, deployment or publication.

## Setup on the receiving computer

Keep this file outside tracked source. Open the existing Engineering Skills source checkout as the workspace. All paths below start at its root. This document contains the assignment and cases. It requires no private plan files, external repositories, source collections or databases from the sending computer.

The reference revision inspected for this assignment was `0325a7e762ab1c5172461bb3b8b65f159e0ad01e`. Line numbers refer to that revision. Locate functions by name if the local revision differs. Use the local revision as found. Never check out the reference revision to make the numbers match.

Read the local `AGENTS.md`, the installed Engineering Router or the owner's source instructions, and the documentation procedure in `docs/architecture/agent-guide.md`. Use the software engineer profile, `skills/software-engineering/SKILL.md`, `skills/knowledge-search/SKILL.md` and the relevant sections of `skills/knowledge-curation/SKILL.md`. Reuse the local knowledge catalog for applicable procedures. Keep the requested work independent of the corpus under construction.

Run this setup once from the source root. It uses the existing project environment and performs no dependency installation.

```bash
git rev-parse --show-toplevel
git rev-parse HEAD
git status --short --branch
uv run --offline --no-sync python -B -c 'import sys, sqlite3; print(sys.executable, sys.version.split()[0], sqlite3.sqlite_version); assert sys.version_info >= (3,12)'
```

The Python requirement comes from `pyproject.toml`. Without a working environment, identify the unavailable command or dependency and continue independent source work. Do not repair an environment that another job uses. Keep existing lockfiles, runtime bindings, active source batches, corpus, catalog configuration and search caches untouched.

**Concurrency.** Establish which local source checkout the active build uses. Editing an imported module in place can change the next worker process. Use an existing independent development checkout and its own existing environment when available. If the running job uses this checkout, restrict work to independent files and synthetic cases that cannot affect it. Defer any conflicting edit until that file is free. Do not move, pause, restart or reconfigure the build. Do not create another checkout, branch or database copy. A shared file has one writer.

## Execution and cost rules

The coordinator owns scope, staged review, commits and the result summary. Assign one bounded implementation at a time to a fresh `gpt-6-luna` worker if available and authorized. Give each worker its section, the affected code, applicable instructions and inputs. Use deterministic commands for inspection and tests. A missing model requires an explicit owner choice for substitution. No runtime LLM calls, embeddings, language-model extraction, automatic reviewers or full benchmark runs.

Start with task 1. Run tasks 2–5 in order where independent. Task 6 uses only the completed paths. If a dependency blocks a task, name the precise dependency and continue the independent tasks. Each task includes its affected tests, user guidance, agent instructions and diagrams. Keep changes in the named modules and their direct tests and documentation. No new service, parallel knowledge store, database migration or replacement reasoning engine.

Use repository fixtures and temporary test databases created from synthetic records only. Use no copies of a canonical database. Never point a fixture at the active corpus. Keep generated files in the test's temporary directory and let its cleanup remove them. Do not run broad discovery against unrelated live or network tests.

For each authorized change batch, follow the local checkpoint and result commit procedure. Preserve concurrent edits and staging. Check only the relevant failing case, an independent control and recovery when applicable. Reuse an existing passing case. If the path already meets the requirement, record the evidence and omit the edit. Never manufacture a change to close a task. Record commit subjects and hashes without agent or personal identity disclosures in the message.


## 1. **Keep the evidence when a rule supports an expired assertion**

**What**

Reconcile the stored reasoning trace, the explanation and the links returned by the existing catalog.

**Why**

At the reference revision, `kb/reasoning.py:308–347` can attach a current proof to an expired assertion while preserving its original `asserted` origin. `kb/catalog_search.py:35–51` follows outgoing premise links only for `derived` origin. This is a concrete difference in the code. Establish the caller-visible effect before changing it.

**Goal**

A reader can follow a valid derivation to the supporting premises and distinguish it from the historical assertion. The historical assertion keeps its dates and identity.

**Inputs**

Use `tests/test_reasoner.py`, `tests/fixtures/reasoner_cases.json`, `tests/test_multi_kb_search.py`, `kb/ontology.sql:185–199`, `kb/reasoning.py:380`, `kb/catalog_search.py` and `kb/mcp_catalog.py`. Check the existing explanation, fact expansion and reverse impact paths separately.

**How**

1. Extend the existing transitive or subclass fixture. Store a dated assertion for the same conclusion that two current premises imply. Choose the fixture date after the assertion expired. Use the ordinary build and reasoning entry point.
2. Compare the stored fact ID, original dates, current trace, ordered premise IDs, rule version, source passages and links in the actual catalog response. Include a still-current direct assertion as a control.
3. If the catalog drops the proof, select links by the relevant stored trace and premises. Preserve schema capability checks, access policy, page limits and existing identifiers. Keep historical and current support distinguishable. Never relabel the old assertion or widen the validity of its passage.
4. Remove one qualifying premise through the supported fixture workflow and recompute. Confirm the old proof no longer establishes the conclusion. Retain the independent assertion.

**Expected output**

One regression case showing exactly what the reader received before and after repair. The explanation and catalog identify the same supporting premises. No false corroboration from the expired assertion.


## 2. **Expose the conditions and limits of a derived answer**

**What**

Carry existing evidence of incomplete meanings, effective date, rule version and inconsistencies into the existing fact and proof readers.

**Why**

`kb/ONTOLOGY.md:148–159` describes incomplete-term marks, dated rules and violations. `kb/reasoning.py:380–411` builds an explanation from steps and passages. A caller needs to know which premise limits a conclusion. A successful query alone cannot establish that the rule applies.

**Goal**

For a requested fact, identify the specific limitation and affected inference. Preserve usable independent results.

**Inputs**

Use `kb/reasoning.py`, `kb/ontology.py` functions `reasoning_record` and `explain_command`, `kb/ontology.sql` views `derived_fact_mark` and `current_fact`, `kb/mcp_catalog.py` fact reader and `proof` helper, `tests/test_reasoner.py` and `tests/test_mcp_catalog.py`.

**How**

1. Reuse the marked and unmarked premise fixtures. Trace the normal fact lookup and existing proof reader. Identify which facts already expose marks and which callers lose them.
2. Add only missing information to the affected path. Return the affected fact, premise ID, meaning or gap, applicable date, and rule reference where available. Keep full proof and citations available on demand. Avoid per-row full proof expansion.
3. Test an exception, a superseded rule and a conflicting finding against the same subject and applicable conditions. Use the existing rule selection and violation records. Surface both sides of a conflict and any recorded resolution policy. Never invent a priority or suppress an opposing source. An unrelated violation must leave the independent answer usable.
4. Compare the requested date and selected rules with the stored run where possible. Identify mismatches precisely. Preserve unknown freshness if the inputs cannot establish it. Keep legacy catalogs readable. A read must never trigger reasoning or a write.

**Expected output**

A compact fact response with a usable path to the exact proof and any relevant limitations. Demonstrate a marked premise, a clean control and a corrected case. Preserve existing response keys and client behavior.


## 3. **Recover related knowledge through existing catalog links**

**What**

Improve retrieval of facts related to an object through its function, counterpart, conditions, terminology and evidence.

**Why**

A literal label can miss applicable material. The same label can also identify unrelated functions. The existing catalog supports forms, linked records, annotations, discovery text and bounded expansion.

**Goal**

Recover an applicable source when the literal fact lookup misses. Preserve the short path when the exact fact answers the question.

**Inputs**

Use `kb/mcp_catalog.py`, `kb/catalog_search.py`, `kb/catalog_ranking.py`, `kb/annotation_schema.py`, `docs/kb-fact-annotations.md`, `docs/kb-search-backend.md`, `tests/test_mcp_catalog.py` and `tests/test_multi_kb_search.py`.

**How**

1. Build a synthetic example with the same component name in two roles. Use a software component that produces a message in one interface and consumes it in another. Give each role a distinct condition, failure and source. Include one attested alias and one ambiguous label.
2. Trace the actual local catalog calls for an exact fact, an alias, a linked entity and a passage found only through discovery. Follow the existing forms, relations and evidence identifiers. Preserve edition, locator, direction, scope and the reason a record matched.
3. Repair only a demonstrated missing link or filter. Keep a related item distinguishable from supporting evidence. Deduplicate references to the same original without merging differing conditions, independent evidence or opposing claims. Preserve the existing request contract and bounded expansion. Do not move engineering decisions into search ranking.
4. Check that the exact query still avoids broad expansion, a cycle terminates, and a partial page or unavailable source reports its actual limit. Keep private records behind current access checks.

**Expected output**

Return the relevant role, condition, evidence pointer and next expansion reference through the normal search interface. Record which source the previous path missed and which new link recovered it. Record returned bytes and calls for the exact and expanded paths separately.


## 4. **Preserve source coverage and recover missing facts**

**What**

Connect existing extraction, review, subject mapping and import records so the build identifies exactly which stage still needs work.

**Why**

An indexed page can contain only a title. A document can have passages with no mapped facts. A legitimate blank page, a missing diagram transcription and an unreadable page require different actions.

**Goal**

An operator can resume at the missing stage and retain completed evidence. Avoid repeating extraction, source review or imports for unchanged work.

**Inputs**

Use `kb/SOURCE-BATCHES.md`, `kb/build.py`, `kb/discovery.py`, `kb/extract.py`, `kb/passages.py`, `docs/kb-ocr.md`, `tests/ontology-engineering/test_source_batches.py`, `tests/ontology-engineering/test_pdf_recovery_retry.py` and `tests/ontology-engineering/test_build.py`.

**How**

1. Reuse prepared synthetic pages for an indexed title with missing figure labels, a verified blank, an unreadable page and a passage with an unresolved subject. Carry physical page number, original source, edition, passage and locator through each applicable stage.
2. Follow the normal batch and build-state readers. For each page distinguish discovery, inspection, transcription, passage, subject mapping, supported fact and rule review. Never require facts or rules for every page. A technical failure must identify the command, input and actual error.
3. Link a missing stage to the existing recovery action. Use existing local typed extraction, OCR or transcription records only where applicable. Keep incomplete evidence retrievable. An ambiguous subject remains unresolved with its candidates and locator until evidence distinguishes them.
4. Supply a corrected synthetic transcription or mapping and exercise the existing retry. Preserve earlier records, stable IDs and unrelated pages. Confirm unchanged replay does not duplicate facts or reprocess successful pages. Reconcile the actual import counts with the batch receipt.

**Expected output**

One normal build result that distinguishes the stages above, names the missing work and shows the corrected page or subject progressing independently. No production import, mass OCR or reindexing.


## 5. **Connect reviewed conditions to rules and check corrections**

**What**

Carry a reviewed statement through the existing rule representation, inference, explanation and correction path.

**Why**

A source can state an obligation for one operating condition and exempt another. A missing premise, an explicit exception and a contradiction have different effects.

**Goal**

An applicable rule produces a traceable result. A missing prerequisite cannot yield a positive conclusion. A change to one premise or rule exposes precisely which answers need reconsideration.

**Inputs**

Use `kb/ONTOLOGY.md`, `kb/ontology.py` function `load_rules`, `kb/reasoning.py` functions `compile_pattern`, `active_rules`, `check_stratification`, `reason` and `explain`, the catalog impact reader, `tests/ontology-engineering/test_rule_files.py`, `tests/ontology-engineering/test_fact_correction.py` and `tests/test_reasoner.py`.

**How**

1. Use an existing reviewed rule fixture or a synthetic software contract with an explicit positive prerequisite, applicability condition, exception and cited passage. Preserve the difference between a statement, candidate rule and active rule. Automate transfer of supported structured fields only. Do not turn arbitrary prose into an active rule.
2. Exercise an applicable case, missing condition, explicit exception and conflicting evidence. Preserve the rule version and each premise. Use existing checks for negation and rule ordering. Never infer a positive condition from the absence of its opposite.
3. Change a rule version or premise through the supported fixture operations. Respect dependency and correction safeguards. Use the existing impact query to identify affected results. Compare old and current conclusions and verify an unrelated result remains valid. Preserve earlier citations in the existing records.
4. Distinguish the impact list from the actual computation. At the reference revision `kb/reasoning.py:308–323` clears derived results and recomputes them. Do not claim incremental inference. Eliminate a duplicate invocation only where the complete existing input identity proves equivalence. A matching date and rule digest alone cannot establish unchanged assertions. Retain the full recomputation path when required.

**Expected output**

One reproducible chain from source to rule to decision evidence and affected consumers. Name the missing premise, exception or conflict whenever it changes the result. Document remaining recomputation cost. No live rule promotion, alternative reasoner or speculative caching.


## 6. **Verify the completed paths and hand back local results**

**What**

Show the effect of the changed code through the ordinary source, catalog and reasoning entry points.

**Why**

A helper test alone can pass while the consumer still loses the evidence. Repeating unchanged tests spends time without adding coverage.

**Goal**

The owner can identify each change and its observed effect from the local commit list and one short report.

**Inputs**

Use the existing test cases and records from tasks 1–5. Keep the same fixtures, query scope and requested result when comparing outcomes.

**How**

1. Select the affected test methods once. The commands below show the repository's unittest syntax. Use the actual changed class or method filter. The examples are independent alternatives. Inspect the selected test for local fixture use before running it.

```bash
uv run --offline --no-sync python -B -m unittest discover -s tests -p 'test_reasoner.py' -k DerivedFactMarkTests
uv run --offline --no-sync python -B -m unittest discover -s tests -p 'test_mcp_catalog.py' -k test_fact_search
uv run --offline --no-sync python -B -m unittest discover -s tests/ontology-engineering -p 'test_source_batches.py' -k test_selected_pdf_batch_can_be_ready_with_explicit_partial_coverage
```

2. Review one complete changed route using its existing test execution. Show the query or source ID, returned evidence, conclusion, affected records, and the independent control. Reuse test output for the handoff. No second validation of unchanged artifacts.
3. Report available counts for calls, returned bytes, records reprocessed and elapsed time per completed case. State the measurement boundary. Report regression or unknown cost directly. Never present byte counts as token counts.
4. Update affected user documentation, agent instructions and architecture diagrams in the same change batch. Check the staged diff and dependency boundaries. Commit only authorized paths. If no repair was necessary, cite the existing case and leave the code unchanged.
5. Give the owner the local starting revision, checkpoint and result commits with subjects, changed paths, evidence, remaining defects and exact blocked dependencies. Keep the report in the existing local work record or the receiving chat. The owner handles all subsequent transfer decisions.

**Expected output**

| Task | Actual input and observed failure | Local change or existing behavior | Reader result and evidence | Cost and remaining defect | Local commit |
|---|---|---|---|---|---|
| One row per task | Identify the specific case | Name the caller and file | State what came back | Name the measured unit or unknown | Hash and subject if changed |

## Scope exclusions

Keep the existing software engineering corpus work separate. Leave active database contents, imports, knowledge selections, production indexes, shared environments and running processes unchanged. Exclude report generation, writing agents, runtime hooks, incident capture, launcher changes, orchestration policy, new classifiers and deployment. Use no other repository. The owner handles all transfers manually.

## Suggested instruction for the receiving coordinator

```text
EXECUTE the attached Engineering Skills independent work assignment in the existing local Engineering Skills source checkout. I authorize the scoped code, tests, documentation, local checkpoints and result commits described there. Coordinate bounded Luna workers serially. Begin with task 1. Keep the ongoing software engineering KB build running unchanged. Skip a conflicting file and continue independent work. Use synthetic fixtures only. Do not synchronize, transfer, push, install, change branches or touch production data. Return the local commit list, observed results and remaining defects.
```
