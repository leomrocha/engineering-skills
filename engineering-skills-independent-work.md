# Engineering Skills | Independent work on the second computer

**Proposed assignment for the receiving coordinator.** Work in the Engineering Skills source checkout only. The software engineering knowledge base build has its own owner and continues under its existing instructions. This assignment concerns the reusable software for reasoning, knowledge acquisition, retrieval, memory, procedure execution, recovery and improvement. It can start before that build finishes.

**Transfer policy.** The owner alone decides whether, when and how to transfer any work. No synchronization, scheduled jobs, remote Git operations, transfers, version reconciliation between machines or shared working directory. Work from the local checkout. Finish with local commits and a local handoff. No external accounts, downloads, installations, deployment or publication.

## Assignment order and boundaries

This file carries the work instructions. The receiving computer does not need the planning archives. Sections 1–5 keep their original numbers. Section 6 defines the common handback and runs last. Sections 7–20 restore the additional assignments. Use one worker per independent change. Assign at most one worker to an unchanged shared caller and give that worker the adjacent cases together.

| Order | Work on the receiving computer | Result |
|---|---|---|
| First | 1, 2, 5 and 7. Reasoning, provenance, validity and correction | A user can follow a conclusion to its premises, see when it applies and recover from changed evidence. |
| Second | 3, 4, 8 and 9. Context retrieval, source processing, extraction and curation | The existing tools can find a missing original and advance its usable evidence without an agent reconstructing the pipeline. |
| Third | 10, 11 and 12. Memory, dependency impact and calculation reuse | The caller retrieves applicable experience before work and reopens only affected results. |
| Fourth | 13, 14 and 15. Procedure composition, execution, conflict handling and recovery | The ordinary authorized execution path consumes a selected method, resolves independent work and reports the outcome. |
| Fifth | 16 and 17. Shared prerequisites, selective routing and skill handoffs | Remove demonstrated duplicate work at the caller that starts it. |
| Sixth | 18, 19 and 20. Diagnosis, tested improvements and artifact ownership | Show how failure affected the completed job, preserve its correction and prevent repeat work. |
| Last | 6. Review the existing results once | Give the owner one local handback with separate commits and observed outcomes. |

**Ownership of concurrent work.** The ongoing software engineering knowledge base job owns its corpus and outputs. The assignments here own generic code and synthetic cases. The short iterations elsewhere own current research question selection, final recommendations, reader report generation, optional prose drafting and live capture configuration. For shared modules, keep commits separate by function. Do not edit the renderer, author reports, enable capture, change a running hook, change the route of a live job or depend on any future integration. The owner chooses any later reconciliation. Neither computer polls the other.

**Implementation rule.** A named path identifies an existing entry point to inspect. A task can close with a working existing path and its evidence. A genuine failure needs the smallest repair at the first incorrect handoff. No work package authorizes a redesign. Cases in this file specify expected behavior for synthetic inputs. They do not claim those failures occurred on the receiving computer.

### Where the assignments came from

| Planning record and section | Assignment carried here |
|---|---|
| Engineering Skills direction, sections 3–4 and operating principles 1–7 | Distinct memory roles, progressive disclosure, profiles, reusable procedures, selective correction and tested learning. Tasks 3 and 10–19. |
| Phase 1, I1–I8 and the elimination and reuse integration plans | Intent, capabilities, context, evidence, recall, execution, result records and failure candidates. Tasks 3, 9–19. |
| Reuse iteration 2, A1–A4d, B5–B8 and D14–D15 | Real caller measurements, handoffs, prerequisites, resumed questions, dependency changes and executable methods. Tasks 9–19. Preserve the reporting contract as a consumer boundary. |
| Execution and validation, priorities 1–9, and reuse iteration 3, Engineering Skills points 1–7 | Rejected inputs, hierarchy, applicability, calculations, recovery, command reuse, verification effort and actual cost. Tasks 10–18 and 20. |
| Diagnostics and replay fixes, conflict resolution and the autonomous engineering direction | Preserve observed causes, user authority, alternatives, supported decisions, online evidence, artifact ownership and verified improvement. Tasks 1–20 as applicable. |

**Previously delivered capabilities.** At the reference revision the repository already contains scoped functional context, investigation groups, goal predicates, conflict notices, impact traversal, calculation reuse, signal capture and usage analysis. See commits `acb70ea`, `e07619e`, `a261a91`, `c70098c`, `1c85580` and `0325a7e`. Commit `ca0640c` repaired the historical 221 ontology competency answers. Keep their original pre-reasoning and post-reasoning phases. Commit `ec3fec0` addressed discovery import date registration. Reopen these only for a demonstrated regression. Earlier replay figures of 16 successful cases, 13 failed expectations and 14 missing inputs belong to that replay. Use a case only when the changed caller and the inputs already match. Do not commission a replay campaign.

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

Follow the assignment order above. Run section 6 last. Reuse earlier results when a later task covers the same change. Task 6 uses only the completed paths. If a dependency blocks a task, name the precise dependency and continue the independent tasks. Each task includes its affected tests, user guidance, agent instructions and diagrams. Keep changes in the named modules and their direct tests and documentation. No new service, parallel knowledge store, database migration or replacement reasoning engine.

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


## 6. **Verify the completed paths and hand back local results after task 20**

**What**

Show the effect of the changed code through the ordinary source, catalog and reasoning entry points.

**Why**

A helper test alone can pass while the consumer still loses the evidence. Repeating unchanged tests spends time without adding coverage.

**Goal**

The owner can identify each change and its observed effect from the local commit list and one short report.

**Inputs**

Use the existing test cases and records from tasks 1–5 and 7–20. Keep the same fixtures, query scope and requested result when comparing outcomes.

**How**

1. Select the affected test methods once. The commands below show the repository's unittest syntax. Use the actual changed class or method filter. The examples are independent alternatives. Inspect the selected test for local fixture use before running it.

```bash
uv run --offline --no-sync python -B -m unittest discover -s tests -p 'test_reasoner.py' -k DerivedFactMarkTests
uv run --offline --no-sync python -B -m unittest discover -s tests -p 'test_mcp_catalog.py' -k test_fact_search
uv run --offline --no-sync python -B -m unittest discover -s tests/ontology-engineering -p 'test_source_batches.py' -k test_selected_pdf_batch_can_be_ready_with_explicit_partial_coverage
```

2. Review one complete changed route using its existing test execution. Show the query or source ID, returned evidence, conclusion, affected records, and the independent control. Reuse test output for the handoff. No second validation of unchanged artifacts.
3. Report available counts for calls, returned bytes, records reprocessed and elapsed time per completed case. State the measurement boundary. Report regression or unknown cost directly. Never present byte counts as token counts.
4. Update affected user documentation, agent instructions and architecture diagrams in the same change batch. Check the staged diff and dependency boundaries. Commit only authorized paths. If no repair was necessary, cite the existing case and leave the code unchanged. Review implementation and evidence together. Reserve an independent review for a disputed result or when an existing procedure requires one. Document one combined source result, without reinstalling anything.
5. Give the owner the local starting revision, checkpoint and result commits with subjects, changed paths, evidence, remaining defects and exact blocked dependencies. Keep the report in the existing local work record or the receiving chat. The owner handles all subsequent transfer decisions.

**Expected output**

| Task | Actual input and observed failure | Local change or existing behavior | Reader result and evidence | Cost and remaining defect | Local commit |
|---|---|---|---|---|---|
| One row per task | Identify the specific case | Name the caller and file | State what came back | Name the measured unit or unknown | Hash and subject if changed |

## 7. **Separate evidence, independent support and invalidated conclusions**

**What**

Trace one claim supported by two editions of a common original, an independent source and a contradictory provision. Carry the dates and source history through reasoning and retrieval.

**Why**

Two citations can reproduce the same statement. A stored proof can explain one valid path without enumerating every justification. Counting either as independent confirmation misleads the engineering decision.

**Goal**

Distinguish direct testimony, repeated editions, inference, opposing evidence and unknown ancestry. Identify the effect of replacing one source.

**Inputs**

Use `kb/fact_attestations.py`, `kb/reasoning.py`, `kb/ontology.sql`, `kb/catalog_search.py`, `tests/test_reasoner.py`, `tests/test_graph_exploration.py` and `tests/ontology-engineering/test_fact_correction.py`. The current trace table has one primary key per fact. Retain that contract.

**How**

1. Follow existing edition, attestation, premise and rule links. Identify independent originals using recorded lineage. Preserve unsourced or unresolved ancestry as unknown. Do not infer independence from different URLs or collapse two different provisions of one edition.
2. Run a synthetic case in which two rules can reach one result. Preserve the explanation actually stored and other available evidence. Mark the limit of proof coverage. Avoid claims that the stored path exhausts possible proofs.
3. Supersede one provision through the fixture's supported workflow. Reuse reverse impact traversal, recompute under the existing rules when required and show the surviving support, affected claims, opposing source and unaffected control. Keep the prior decision evidence available outside the replaced inference run.

**Expected output**

A source change produces an identifiable set of affected claims. A claim with surviving support retains a cited justification. A claim dependent only on withdrawn support loses that justification. Preserve unresolved conflict references for the consuming caller.


## 8. **Connect typed extraction, subject mapping and rule preparation**

**What**

Carry text, table, diagram and media evidence into attributable facts and reviewable rule candidates.

**Why**

A passage count says little about the number of usable claims. A valid value can attach to the wrong subject, condition, unit, cell or edition.

**Goal**

Recover every supported field from an existing structured source, retain the exact missing field and require evidence before any rule becomes active.

**Inputs**

Use `kb/extract.py`, `kb/table_import.py`, `kb/annotation_schema.py`, `kb/media_reference.py`, `kb/passages.py`, `kb/ontology.py`, `docs/media-reference-interface.md`, `tests/test_annotation_schema.py` and `tests/test_media_reference.py`. Follow the existing source-batch review path.

**How**

1. Use synthetic data with two subjects, a heading shared by two rows, different quantities, a footnote exception and an image. Map each claim to the correct subject, predicate, object, value, unit, language, edition, locator, condition and origin. Retain original terms and attested aliases. Preserve unsupported or competing subject matches for review.
2. Carry page, table row, column, figure or source-element location into the existing authorized citation. For an HTML image with no nearby text, inspect the supported passage or source-statement route. Preserve page URL, exact image URL, occurrence locator, path, digest and MIME type. Keep bytes external. Never fabricate a text span. If neither parent form represents the evidence, record the missing relation precisely.
3. Keep discovery text, OCR, transcription, asserted fact, rule candidate and derived result distinct. Transfer applicability, exclusions and evidence into the existing review input. A missing premise remains explicit. Route a correction through existing identity and history checks.
4. Demonstrate a quantity query that cannot take the value from one quantity and the unit from another. Retain conflicting facts for inspection. Report typed facts, mapped relationships, unsupported claims and rule candidates separately.

**Expected output**

A reviewer can trace each fact or candidate to the original location, resolve an ambiguous subject and resume without a duplicate assertion. The running corpus receives no writes.


## 9. **Automate source reconciliation, search recovery and resumption**

**What**

Connect the existing build-state, catalog, discovery, OCR and recovery commands. Remove manual schema guessing, duplicate acquisitions and repeated searches.

**Why**

A missing dependency, incomplete index, empty page and unresolved question each require a different next operation.

**Goal**

The next permitted local operation follows from the actual failure and retained evidence. A covered question reuses its answer.

**Inputs**

Use `kb/build.py`, `kb/discovery.py`, `kb/ocr.py`, `kb/catalog_search.py`, `kb/search_index.py`, `kb/mcp_catalog.py`, `tests/test_discovery.py`, `tests/test_search_index.py` and `tests/test_search_kbs_time_limit.py`.

**How**

1. Match the source register, edition, URL, digest, representation, prepared batch and prior receipt. Select the documented command for the next missing stage. Use public schema and capability information. Preserve source IDs on retry. Do not acquire external material.
2. Test an unavailable reader, dependency failure, incomplete page, stale search sidecar and unavailable alias separately. Keep the original error and its superseding correction. Select the supported fallback, scope and recovery token. Never turn partial coverage into a negative finding.
3. Exercise pagination with a snapshot and cursor, a later required group and an exact repeat. Preserve the first unfinished question, accepted and rejected candidates with reasons, original locator and completed sibling questions. A changed snapshot invalidates its dependent cursor. Detect identical stalled attempts.
4. Pass only references and the missing question to the existing caller. Expand the needed record once. Reuse the same compatible connection and permissions. Never rebuild a search sidecar from a read request. Keep a direct exact lookup short.

**Expected output**

Demonstrate the supported command sequence and the actual response for a miss, fallback, resumed answer and stale input. Count repeated catalog inventories, broad queries, evidence reads and launches avoided.


## 10. **Connect the five memory roles to the actual request**

**What**

Use the existing Associative Memory and Retrieval Module to join the current task, prior cases, semantic knowledge, procedures and owner decisions.

**Why**

The current function and interface determine whether an otherwise similar result applies. An earlier failure may supply the correction that a new attempt needs.

**Goal**

A scoped request retrieves relevant conditions, permitted methods, valid decisions and prior failure evidence before choosing work.

**Inputs**

Use `harness/state.py` function `functional_context`, `harness/operations.py` functions `prepare_functional_context`, `recall_projection` and `recall_task`, `harness/planning.py`, `tests/test_phase1_recall.py` and `tests/test_stage_decisions.py`.

**How**

1. Map working memory to active goals and stages, episodic memory to attempts and corrections, semantic memory to pinned claims, procedural memory to registered methods and decision memory to scoped owner choices. Keep one authoritative record per item. Associative retrieval follows links. The authorized operation decides whether to apply a result.
2. Use the same identifier at two interfaces with different functions. Carry occurrence, revision, role, counterpart, operating conditions, restrictions, failure mechanism, open decision, applicable procedure and evidence links. Distinguish required conditions from retrieval leads.
3. Recall a failed attempt and its later repair, a rejected assumption, an expired exception and a valid decision. Preserve actor, project, session and authority boundaries. A prior approval cannot grant a new effect. Exclude unrelated records before the handoff.

**Expected output**

The normal task receives a compact structured record specific to each interface. It can reuse a supported choice, avoid the rejected attempt and name the unresolved condition. No new memory database or automatic continuation across sessions.


## 11. **Propagate changes through decisions, stages and results**

**What**

Connect knowledge impact traversal to the exact work that can reuse or invalidate a prior result.

**Why**

Changing a governing assumption can invalidate an unchanged artifact. Changing a description can leave its engineering result valid.

**Goal**

Reopen the affected work only. Retain valid siblings and show where dependency coverage ends.

**Inputs**

Use `kb/catalog_search.py` impact operations, `harness/planning.py` functions `dependency_keys` and `affected_stages`, `harness/operations.py` functions `stage_kb_impacts`, `stage_observed_impact` and `stage_eligibility`, `tests/test_stage_integration.py` and `tests/test_planning.py`.

**How**

1. Use a controlled dependency chain from provision to assumption, intermediate result, decision and consumer. Add an independent branch and a newly affected neighbor. Exercise a revised rule, corrected input and explicit rejection independently.
2. Deduplicate identical changed roots within one observation. Preserve scope, snapshot, direction, relation and path. Reuse one traversal across compatible checks. Do not use partial coverage as proof of independence.
3. Invalidate only the appropriate level. A changed limit requires reassessment. A changed computational input requires recalculation. A presentation edit should leave both intact. Keep an unresolved boundary local to the dependent result.

**Expected output**

Show the affected IDs and reasons, unchanged IDs, actual reruns, reused outputs and any uncertain dependencies. A blocked descendant leaves the independent branch usable.


## 12. **Reuse equivalent operations and preserve calculation evidence**

**What**

Identify equivalent work before dispatch and preserve the calculation, inputs and assumptions at execution time.

**Why**

Repeated occurrences may share an expensive computation while differing in applicability or final judgment.

**Goal**

Compute an eligible shared result once. Keep each occurrence's decision and verification independent.

**Inputs**

Use `harness/operations.py` calculation reuse and comparison paths, `harness/capabilities.py`, `harness/planning.py`, `skills/feature-tolerances/scripts/assess.py`, `tests/test_phase1_guards.py` and `tests/test_phase1_capabilities.py`.

**How**

1. Reconcile procedure and formula revision, inputs, source references, assumptions, units, frame, datum, direction, precision, authorized scope and conditions. Preserve both the original and normalized quantities. Require known equivalence for reuse.
2. Store the existing calculation reference, parameters, intermediate values needed to reproduce it, result, uncertainty and applicable limits with the receipt. Keep the engineering limit separate from numerical processing precision. Never invent a physical tolerance.
3. Exercise equal inputs on different occurrences, one changed condition and one rejected result. Pass the selected characteristic and current rule to the existing evaluator. Preserve one-sided or bounded limits and open measurements. Reuse the raw observation when only the rule changes.
4. Compare the observed effect to the actual required outcome. An available result or successful command alone cannot certify that outcome. Prevent duplicate writes when the prior artifact and requested revision already agree.

**Expected output**

One shared computation supplies two independently justified decisions. A changed input reopens its consumers. A missing condition identifies the affected decision and preserves measured data.



## 13. **Select and compose the procedures required by the decision**

**What**

Use the existing planner to offer applicable procedures and stages for the requested outcome. Carry the selected route into execution.

**Why**

A list of skills leaves the user or agent to establish the work order, evidence and stopping point.

**Goal**

Distinguish a request for feasibility, a comparison, a detailed design and a production procedure. Resolve prerequisites before dependent detail.

**Inputs**

Use `contracts/engineering-plan.json`, `contracts/capabilities.json`, `harness/planning.py` functions `procedure_routes`, `compare` and `revise`, `harness/procedure.py`, `tests/test_planning.py` and `tests/test_procedure.py`.

**How**

1. Connect the selected outcome and authority to the existing procedure inputs, prerequisites, outputs, applicability, evidence requirements and review conditions. Show applicable alternatives with the first useful result, limits and cost basis when they change the decision.
2. Start at the level that can settle the question. Use an interface concept, detailed contract and deployment sequence as three stages of one synthetic product. Respect an owner-reserved concept decision. Continue independent investigation while that decision remains pending.
3. Revise the existing route after a requirement change. Preserve completed compatible stages. Feed the earlier stage's actual result into the next input. Check feasibility and evidence before committing effort to dependent details.

**Expected output**

One scoped request ends at its requested level. A more detailed request reuses compatible work and advances through the remaining stages. The operator sees exactly which choice requires their decision.


## 14. **Execute existing commands and remove redundant handoffs**

**What**

Connect the authorized execution caller to an eligible registered function, script or composed procedure. Preserve preview behavior.

**Why**

The reference `prepare` function returns `AVAILABLE` in several branches. That is a correct preview response. A defect exists if an authorized execution request ends there despite a supported operation with satisfied prerequisites.

**Goal**

Return the requested effect once with the existing command. Avoid model dispatch wherever code already determines the action.

**Inputs**

Use `harness/capabilities.py` function `resolve`, `harness/operations.py` functions `prepare` and `run`, `harness/cli.py`, `harness/action_mcp.py`, `contracts/capabilities.json`, `tests/test_phase1_capabilities.py` and `tests/test_phase1_intent.py`.

**How**

1. Trace an eligible operation beyond the existing status and inventory handlers. Reuse an applicable verified result first. Then select an existing function, script or composed procedure according to the registry and current permission. Keep the approved command arguments typed and bounded.
2. Compare the preview, denied request, missing input, ambiguous method and explicit execution paths. Execute only through a registered supported handler. Never evaluate arbitrary prompt text or database content as a command.
3. For an ordinary transfer use the existing file operation and its result. Do not start engineering discovery, recursively inspect contents or reopen the destination unless the requested property or a concrete failure requires it. Do not add host interception.

**Expected output**

One real synthetic caller receives the expected value or effect with a recorded invocation count. Preview and denied actions produce zero effects. An eligible repeat produces no new execution.


## 15. **Recover blocked work and apply per-instance decisions**

**What**

Use the existing goal, attempt and conflict mechanisms to choose the next authorized action and keep independent operations running.

**Why**

An incomplete input, a recoverable failure, an uncertain external effect and an owner-reserved choice require different actions.

**Goal**

Resolve the cases the system can resolve. Raise every conflict and the policy used. Isolate only the dependent effect.

**Inputs**

Use `harness/operations.py` functions `validate_goal`, `continue_goal`, `compare_reuse_candidates` and `conflict_projection`, `harness/policy.py`, `tests/test_conflict_surfaces.py`, `tests/test_phase1_guards.py` and `tests/test_harness.py`.

**How**

1. Exercise a strict choice, a permitted reversible provisional choice and delegated continuation to the goal. Respect the current per-item exception, protected targets and authority expiry. Retrieve scoped project decisions, admissible evidence and procedures before asking for information.
2. Expose conflicting receipts and sources with identifiers, exact incompatible fields, consequences, policy source and revision, selected alternative, rejected alternatives and correction route. Keep an unresolved conflict visible even when work continues. Never select by recency alone without an applicable policy.
3. Reconcile an uncertain effect by request ID before retry. Use a changed input, supported recovery action or existing bounded transient retry. Keep deterministic failures from cycling. Name the missing input, actual attempted step, received response and remaining recovery.
4. Test a false value that satisfies a negative requirement and one that fails a positive requirement. Retain recovery links. A scoped instruction to stop one operation affects that operation. Do not infer a global instruction from the isolated word in quoted material.

**Expected output**

An independent result completes while the disputed operation follows its own authority. A correction invalidates the dependent outcome. The caller reports the remaining decision, its evidence and every applied policy.


## 16. **Eliminate repeated prerequisite and environment work**

**What**

Share verified prerequisites and evidence across compatible steps of an authorized operation.

**Why**

Repeated interpreter launches, catalog inventories, state reads and file scans can dominate a short task.

**Goal**

Eliminate measured duplicate work while preserving freshness, authority and failure recovery.

**Inputs**

Use `harness/state.py`, `harness/operations.py` functions `prior_lookup_receipts`, `check_stage_inputs` and `run`, `harness/worker.py`, `tests/test_harness.py`, `tests/test_stage_integration.py` and `tests/test_phase1_retrieval.py`.

**How**

1. Trace one ordinary multi-step task through the existing launcher, journal, catalog, source checks, worker handoff and result reuse. Identify reads and launches that consume identical verified inputs. Reuse the existing interpreter, connection and request-local observation map where compatible.
2. Pass the current environment identity, relevant procedure and source revisions, eligible prerequisite results and the remaining task to the next authorized consumer. Do not repeatedly invoke environment setup, refresh dependencies or rescan an unchanged collection.
3. Exercise an input change, permission change and separate session. Refresh only what changed and retain required safety checks. Avoid persistent caches, permission caching and sharing private state across users or sessions.

**Expected output**

Report before and after counts for interpreter starts, journal reads, catalog enumeration, file reads and worker assignments against the same result. Identify mandatory reads separately.


## 17. **Improve routing, profiles and prompts at the actual consumer**

**What**

Select the operation before the specialty. Connect procedure applicability and exclusions to the current skill and worker handoff.

**Why**

A keyword match, quoted example or unrelated file extension can load the wrong specialty. Duplicate instructions and repeated attachments add work.

**Goal**

Select all required obligations and relevant sections without sending unrelated material or losing engineering guidance.

**Inputs**

Use `contracts/route-sections.json`, `contracts/capabilities.json`, `profiles/README.md`, `scripts/package.py`, `harness/operations.py` functions `classify_prompt` and `render_prompt_route`, `tests/test_phase1_context.py`, `tests/test_phase1_intent.py` and `tests/test_phase1_replay.py`.

**How**

1. Reuse the existing intent and route cases. Distinguish discussion about an assessment from an assessment request, a quoted instruction from an order, research from execution, and a direct command from a specialized operation. Read the actual delivered route, owner, required sections and refusal reason.
2. Use existing profile responsibilities, exclusions, evidence, methods and handoff conditions. Reuse the current capability and section contracts. Correct only a demonstrated trigger, missing obligation, incompatible section or duplicated load. Preserve the source and package generation process required by the repository.
3. Pass the request reference, changed decision, exact source locator, unresolved input, protected facts and required result to workers. Omit a handoff when a script supplies the complete answer. Preserve mandatory instructions. Measure bytes and duplicate transfers without forcing reduction or deleting material to reach a target.

**Expected output**

An applicable request reaches its required method. A neighboring request avoids the unrelated specialty. Show the real consumed sections, retained obligations and repeated bytes removed. No live hook or installed configuration changes.


## 18. **Measure failures and intervention during the whole job**

**What**

Connect existing event producers to online failure evidence, recovery and workflow measurements. Keep activation separate.

**Why**

The usage reader already detects repeated checks, premature completion, unsupported completion and avoidable questions from supplied fields. Missing producer data can leave those detectors silent.

**Goal**

Identify which event reached each detector, the actual problem and the next correction without an extra model call.

**Inputs**

Use `harness/incidents.py`, `harness/operations.py` function `operation_incident`, `harness/workflow_usage.py`, `tests/test_incidents.py`, `tests/test_execution_incidents.py` and `tests/test_workflow_usage.py`. Use owner-private synthetic fixtures only.

**How**

1. Trace a submission, operation attempt, failure, correction and recovery through their actual handlers. Preserve project, event ID, timestamp, attempt, stage, procedure revision, expected and actual effects, evidence and correction references. Log a direct user complaint, insult, escalation or repeated correction as a failure signal. Keep severity, recurrence and user judgment separate from any unverified cause. Distinguish quoted examples and code.
2. Reuse the existing append-only path without a file lock or full-log reread for live incidents. Preserve authorized private ownership, duplicate-delivery identity and recoverable errors. Check disabled behavior, missed events and false matches. Never infer capture from a final report.
3. Join the existing question, goal, attempt and receipt fields at their producer. Distinguish an explicit available answer from an owner-reserved decision. Detect early handback with eligible work remaining, a repeated check on unchanged evidence and completion without the requested effect. Avoid flagging a justified independent check or a changed input.
4. Attribute costs to the entire job including failed attempts, reviewers, corrective work and monitoring. Reuse available event times, token classes, bytes, reads, launches and direct user corrections. Include first usable effect, waiting time, recovery, failed or abandoned jobs, required versus avoidable interventions, evidence available/retrieved/applied and useful completed outcomes. Preserve unknown coverage and denominators. Count overlapping wall time once.

**Expected output**

One synthetic timeline links a complaint, observed failure, recovery and unaffected task. A second delivery of the same event remains identifiable. Distinguish actual usage from proxies. Do not enable live logging, create a dashboard or add a monitoring agent.


## 19. **Turn demonstrated failures into tested procedure improvements**

**What**

Connect recurring incidents and expensive successful work to the existing case reviewer and verified-improvement workflow.

**Why**

A list of candidates leaves an agent to reconstruct the failed step, missing evidence and successful correction. The Phase 1 plan specified a read-only candidate for one retained failure reference.

**Goal**

Produce a reproducible candidate from existing records. Keep proposal, qualification and owner adoption separate.

**Inputs**

Use `scripts/package.py` function `review_case`, `harness/workflow_usage.py`, `skills/verified-improvement/logbook.py`, `skills/verified-improvement/check.py`, `kb/IMPROVEMENT-LOOP.md` and `tests/test_improvement_loop_tools.py`. At the reference revision the logbook lists skill and knowledge candidates and exposes `improvement-start`. Check for an equivalent single-reference path before adding one.

**How**

1. Group cases by procedure revision, scope, conditions and outcome. Preserve first failure, corrections, occurrences, rejected trials, applicable evidence and the repair. Distinguish absent knowledge, missed retrieval, wrong procedure, skipped command, stale state, wrong application and a tool failure.
2. Reuse the read-only reader where possible. If no equivalent exists, implement the planned `candidate REF` lookup in the existing logbook before its mutating action path. Use committed entries and existing read safeguards. Never create or repair the logbook from a read. Return a precise missing or pending reference. Keep this separate from live incident append.
3. Bind the candidate to its first failing step, resource and rule pins, original expected and observed behavior, general applicability, counterexample and successful recovery. Choose the existing procedure or command first. Route a genuine knowledge omission to curation. For deterministic repeated work identify the exact missing script connection.
4. Exercise the original failure, a counterexample and an unaffected success using the existing qualification mechanism. Keep expected results independent of the proposed change. Retain evidence if the candidate fails. Never activate a procedure, promote a rule or rewrite instructions because of one incident.

**Expected output**

A read-only candidate can be reconstructed from a retained reference, traced to the correction and assessed against the same cases. No implicit learning, deployment or new background process.


## 20. **Keep durable evidence separate from disposable work**

**What**

Enforce artifact purpose, ownership, retention and reuse at the producing command.

**Why**

Repeated copies consume disk space. Treating a retained result as temporary can destroy the evidence needed for recovery.

**Goal**

One authoritative artifact serves its consumers. A retry or interrupted job preserves prior work.

**Inputs**

Use `harness/state.py`, `harness/procedure.py`, `harness/operations.py`, `kb/build.py` and the affected existing fixture tests. Respect project-owned locations and the distinction between retained records and temporary files.

**How**

1. Identify each original, durable private result, review record, published artifact, recoverable intermediate and disposable buffer by producing operation and existing references. Use the existing owner paths. Keep retained evidence out of scratch storage. Never infer disposal authority from a directory name.
2. Reuse an existing compatible artifact. If a durable write or registration fails, preserve the prior artifact and recover from the last successful receipt. A missing derivative requires recovery of that derivative only. Avoid copying originals or databases for comparison.
3. Test an interrupted synthetic write, a successful retry and an unrelated pre-existing file. Remove only disposable files created by the test through its existing cleanup. No workspace sweep, deletion of user material, archival rewrite or automatic relocation.
4. Report artifact counts and bytes created, reused, retained and discarded by purpose. Record unexpected duplicates and leftover temporary data where observed. Do not scan unrelated folders to collect measurements.

**Expected output**

The fixture proves recovery without duplicate work, loss of prior evidence or a change to the unrelated file. The result identifies the retained location and its consumer.



## Scope exclusions

Keep the existing software engineering corpus work separate. Leave active database contents, imports, knowledge selections, production indexes, shared environments and running processes unchanged. The source assignments cover generic behavior only. Keep report generation and its optional writer, live capture activation, host setup, launcher deployment, local project adapters and current short iteration work with their existing owners. Use no other repository. The owner handles all transfers manually.

**Retained for later discussion only.** The direction records a possible alternate host experiment, local linguistic classification and embedding evaluation, an optional development view and an observer. The owner excluded the host, classifier, new provider integration, automatic cross-session continuation and broad benchmarks from this work. The view and observer remain ideas. Do not start any of them. Use existing results and local command output for visibility. Automatic procedure adoption and promotion remain outside this assignment.

## Suggested instruction for the receiving coordinator

```text
EXECUTE the attached Engineering Skills independent work assignment in the existing local Engineering Skills source checkout. I authorize the scoped code, tests, documentation, local checkpoints and result commits described there. Coordinate bounded Luna workers serially. Use the assignment order near the top. Complete sections 1–5 and 7–20, then section 6. Give each worker only its relevant assignment, common rules and evidence. Skip a covered repair with the evidence that settles it. Keep the ongoing software engineering KB build running unchanged. Skip a conflicting file and continue independent work. Use existing tests and synthetic cases only. Do not synchronize, transfer, push, install, change branches or touch production data. Return the local commit list, observed results and remaining defects.
```
