# Engineering Knowledge Base Rework Plan

Revision 2. Preserves the previous rework plan and adds the source priority and repeatable source procedure.

## 1. Purpose and scope

1. Encode engineering knowledge that reasoning engines, MCP servers, skills, and agents can find, link, and use directly.

2. Support finding reasoning sources, protocols, checklists, tools, materials, and components.

3. Support selecting a protocol, following a process, producing checks, evaluating conditions, selecting candidates, and reaching a decision.

4. Cover the resource types actually present in engineering books, standards, manuals, and other sources. The initial resource types below do not limit the subject matter.

5. Use encoded records for routine work. Read a Markdown checklist, tool explanation, or extract when it adds needed context. Open the original source only when needed. Keep the source link, exact edition, and section for reference and verification.

## Execution order and usable increments

1. **NASA systems engineering first.** Work through the NASA Systems Engineering Handbook (NASA/SP-2016-6105 Rev. 2) in section order. Verify the complete edition. Keep the 2007 predecessor separate. Link to NPR 7123.1D where the directive supplies a governing requirement. Keep guidance and requirements distinct.

2. **ESA systems engineering alongside NASA.** Confirm the title and edition of the general ESA handbook or guidance. Proceed with verified ESA PSS requirements and software architectural design material while resolving gaps. Verify reproductions against an official or authenticated archive when available. Do not mark missing pages as covered.

3. **Building architecture next.** Locate a general building design or architectural programming handbook. Start with design briefs, site constraints, space requirements, project stages, and applicable checklists. Reuse IFC and commissioning records when the workflow reaches those stages. Keep building architecture separate from software architecture. Test and deliver an installed architecture skill increment before waiting for thermal simulation completion.

4. **Building thermal simulation after architecture.** Work through the pinned EnergyPlus Input Output Reference for model inputs and outputs. Use the OpenStudio guide when measures manage the inputs. Then encode ASHRAE Standard 140 test procedures and link NREL BESTEST-EX and Modelica benchmark cases. Keep published reference results separate from project results.

5. **Remaining sources after the first usable foundation.** Reuse the existing records. In each domain, use general handbooks and governing standards before specialized procedures, then worked cases and investigations. Priority does not change source authority or applicability.

6. **Parallel research preparation.** Proposed source work (complex task): one NASA inventory, one ESA inventory, then an architecture inventory. Each report records edition, contents, access limits, and direct links. This document does not launch agents.

7. **Source queue.** Use [Engineering Knowledge Base Source Priority](engineering-kb-source-priority.md) for all 49 linked sources and two research slots. The queue is separate from the record of actual progress.

## Repeat the same procedure for every source

1. **Identify.** Pin the source title, edition, link, rights, and accessible pages. Inventory chapters, sections, appendices, tables, and checklists.

2. **Encode.** Work through the inventory in order. Store concepts, rules, steps, equations, tools, material properties, component constraints, tolerances, examples, and exceptions where applicable. Keep permitted extracts and exact locators. Record our revision separately from the source edition.

3. **Link within the source first.** Connect the procedures, checks, checklists, requirements, dependencies, and tools that make the source usable.

4. **Link across sources after both are encoded.** Record agreement, disagreement, differences in scope, and shared source lineage. Count independent sources, not copies or editions. Use agreement as a data point, not proof of authority or a new procedure.

5. **Verify and deliver.** Test an installed skill or the shared interface against a decision within the completed scope. Check pass, fail, and missing-input branches. Deliver a usable workflow as soon as its tests pass. Continue through the remaining sections.

6. **Save progress.** Save a downloadable ZIP each hour while work is running. Record what is usable, pending, unavailable, or restricted. Do not switch books because a ZIP was due.

## 2. Reuse all previous checkpoints

1. Start with the delivered Engineering Skills 0.4.5 package and checkpoint 15. Pin both by SHA-256.

2. Inventory checkpoints 01–15. Use their artifacts, additive exports, ledger, source pins, rule versions, and test records where available. If an artifact is missing, record the gap and recover it from existing archives before considering new acquisition.

3. Treat the cumulative checkpoint 15 records as the migration baseline. Do not copy the same record fifteen times. Preserve every reachable original record, edition, relationship, rule version, and historical source reference. Never silently rewrite an issued checkpoint.

4. Create a rework ledger by checkpoint, source, and section. Record existing IDs, new resource IDs, migration or extension status, test coverage, unresolved conflicts, and missing material.

5. Prefer improving coverage of existing sources before adding unrelated sources. Reuse current code, templates, skills, database schema, exports, and tests where they already meet the requirement.

## 3. Encode and link resources

1. Support concepts, relationships, definitions, requirements, recommendations, assumptions, equations, reported results, worked examples, reasoning checks, protocols, processes, checklists, tools, materials, components, and reference records.

2. Encode protocol applicability, stage, goals, inputs, prerequisites, ordered steps, branches, exceptions, outputs, stop conditions, and acceptance criteria.

3. Encode reasoning checks with input types, units, conditions, calculations or comparisons, and outcomes. Preserve PASS, FAIL, UNKNOWN, CONFLICT, and NOT_APPLICABLE where supported. Do not turn a worked example into a general requirement.

4. Use typed links with stable IDs. Support links such as verifies, depends on, uses, produces, applies to, contradicts, and supersedes. Keep subject and scope filters. Record why a rule or resource was selected.

5. Keep references such as encyclopedias, Wikipedia, DBpedia, or tool manuals linked at the point where they help. Label what each source supports. Do not use terminology references to establish requirements they do not contain.

## 4. Checklists, tools, materials, components, and tolerances

1. Store checklists and ordered checklist items in their own SQLite3 tables. Record each item’s applicability, action, required input or observation, completion criterion, and linked requirement or protocol step.

2. Generate a readable Markdown file for each versioned checklist. Keep item IDs, order, conditions, and criteria aligned with the database records. Test that they match.

3. Store tool capabilities, required inputs, outputs, units, limits, and tool versions. Link the manual and a usage example where supported. Provide readable tool explanations. Discovering or selecting a tool does not authorize running it.

4. Store material family, grade, condition, properties, units, test methods, and operating conditions. Distinguish specification limits, typical values, and measured values.

5. Store component type, interfaces, dimensions, ratings, constraints, and compatibility. Use manufacturer part numbers and datasheet revisions for specific parts. Search and select against a stated goal, requirements, environment, load, and interfaces. Explain met, failed, and unknown constraints. Selection is not approval for use.

6. Store tolerance quantity, nominal value, permitted limits, units, inspection method, purpose, scope, and exceptions. Separate design tolerance, measurement uncertainty, and process capability. Permit different goals to select different limits for the same feature.

## 5. Separate our versions, source versions, and dates

1. Give each resource a stable ID and our own record revision. Give each database snapshot its own version and record membership.

2. Keep the source edition, revision, or release separate from our record revision. A correction to our encoding must not imply a source revision.

3. Record source writing, publication, revision, and effective dates where known. Record our creation, encoding, revision, review, and verification timestamps. Keep applicability start/end dates separately. Mark unknown dates as unknown.

4. Preserve historical replay against our pinned record versions and source editions. Retain conflicts and report when a change invalidates only particular dependent decisions.

## 6. Keep common and private knowledge in separate files

1. Use two SQLite3 files for now: a common database for approved reusable records, and a private/project database for private notes, project observations, decisions, local rules, and draft improvements.

2. Keep PRIVATE and PROJECT access scopes distinct within the private/project side. Do not expose it through the common read or export interface.

3. Let private/project records refer to common records by stable ID and version. Do not let the common database depend on a private reference.

4. Promote only reviewed records. Check the content, rights, and dependencies of every COMMON export. Never export the private file.

5. Keep the record model and query interface separate from SQLite3-specific details. Revisit storage when measurements show a limit. No database-engine migration in this plan.

## 7. Make the records available to software

1. Preserve BM25, exact-ID lookup, subject and edition filters, JSON Lines, and RDF exports. Keep OWL 2 as a structure reference, not a required storage engine.

2. Reuse the existing rule checker when it can evaluate a decision. Add the query or evaluation operations needed for the implemented case. Do not claim general inference or semantic search from a search result or this checkpoint alone.

3. Provide a shared query and evaluation interface. Expose it through MCP so skills, agents, and reasoning engines do not each implement different rules.

4. Return structured results: selected resource versions, steps, inputs, conditions, outcome, missing facts, and source references. Offer extract or original-source retrieval as a separate fallback operation.

## 8. Feed later improvements from actual work

1. Reuse the append-only logs, compacted batches, prior decisions, and test results. Read original log entries where detail is missing.

2. Treat user corrections, repeated requests, and explicit confusion or frustration as private improvement inputs. Preserve links to the original request, response, correction, and outcome. Count repetitions without erasing occurrences.

3. Create a skill candidate when the skill used available knowledge incorrectly. Create a knowledge candidate when a fact, condition, link, or protocol branch is missing or wrong.

4. Keep the tenth-compression log improvement cycle and three-checkpoint joint review separate. Do not publish, submit a pull request, or promote a private candidate automatically.

## 9. Verify coverage and deliver increments

1. Build one end-to-end protocol from an existing source first to test the full vertical path. Requirements verification is a candidate. This first slice validates the interfaces; it does not replace reworking all earlier checkpoints.

2. Test resource discovery, protocol and process branches, checklist use, reasoning checks, material and component selection, and tolerances for different goals.

3. Test pass, fail, missing input, conflicting input, and outside-scope paths. Require the routine case to work from encoded records alone. Verify that only genuinely unresolved cases need an extract or original source.

4. Test historical replay, our revision versus source edition, date handling, Markdown/database agreement, source licenses, and private-to-common export isolation. Run provider-independent package and integrity tests.

5. Report coverage by checkpoint, source, section, and resource type. Mark what is searchable, encoded, verified, still missing, or blocked. Report decisions supported and branches verified in addition to document counts. Do not claim full rework until the ledger and tests show it.

6. Preserve each delivered checkpoint. After integration deliver the full skills package, full new database checkpoint, readable artifacts, and the rework ledger. Keep in-progress artifacts private.


## Owner priority update after 0.5.21

Structural calculations are the next encoding and installed-skills increment. Reuse the Luna structural inventory and pin each publisher, jurisdiction, edition, equation, units, inputs, assumptions, limits and worked comparison. Qualify the installed structural engineer workflow.

Resume building architecture after structural calculations. Preserve the existing European backlog and the US, Mexican, Salvadoran, Jamaican and Peruvian coverage. Resume with additional regional and community records at the saved architecture position. Keep the materials and physics simulator queue. Independent NASA and ECSS reviews retain their own resume positions.


## Owner development stop

1. Finish the structural calculations increment.
2. Next finish the related open-source materials and physics software workflows. Verify publisher references, versions, benchmarks, units, assumptions and limits. Label actual software execution separately from offline workflow tests.
3. Seal the complete verified skills, database, coverage, plan and resume ZIP. Save a downloadable copy outside this VM and pause development.
4. Archive the architecture resume point and all other work for later. Architecture does not resume automatically. Independent prior NASA and ECSS work is preserved.
