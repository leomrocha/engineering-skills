---
name: engineering-writing
description: Write or revise engineering plans, proposals, research findings, reports, summaries, and technical replies using complete numbered items with evidence, reasons, actions, and methods.
---

[Controlled-language operator workflows](../../docs/controlled-language.md).

# Engineering writing

Use across engineering personas when the task calls for a plan, technical explanation, research report, status summary or revision of any of these. Apply it in chat and in documents. Apply every applicable project instruction. Use the requested scope, available project records and any accepted example as inputs.

Select `engineering-controlled-language` by installed skill ID. If the client did not install it and the project has a verified runtime binding, resolve that ID from the project root with `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py resolve engineering-controlled-language`. Otherwise apply the standalone language fallback below. Apply this skill's format and evidence checks in the same review.

## Resolve the document language brief

From a project with a runtime binding, run `uv run --no-sync python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/writing_profile.py brief --document ID --task TASK --language LANG --mode MODE`. Set `MODE` to `discussion`, `draft`, `final` or `standard`. Use `--profile` for an explicit user choice and `--term` for a controlled-language passage lookup. Share the first brief with all contributors. Pass its JSON as `--pin FILE` for later turns of the same document and pass section-specific rules separately. Refresh the brief when its context changes. Check the returned operation status before claiming a lookup or formal check ran.

Apply coherence checks during live composition. Use a bounded check for drafts and additional passes the user requests. For final reports, review wording and meaning first, then recheck changes and the combined document. For a named standard, use the edition-specific audit and record checks that could not run.

## Select an opening for the reader

Match each requested output with its entry in the hook's `writer_instructions.responses`. Answer the direct question in the first sentence. Preserve the author's format, scope, restrictions and evidence requirements. Use the original request and project rules when the hook omits an entry or a reference fails. State which fact, revision or source limits the answer and continue independent outputs. Omit instructions to the writer from the answer.

For a correction, verify the exact file revision or identify the exact earlier answer in the current host conversation. Match the table header and the target cell. Preserve the bytes outside that cell. If you cannot verify the table or identify one cell, name the gap and answer independent questions from current evidence. A task receipt can identify work. It supplies no prior answer revision.

Use [Communication review](../engineering-controlled-language/references/communication-review.md) when drafting or reviewing an answer or document. Apply the same procedure to plan reviews and to every message the prompt hook generates. Review each item once in context. Correct each defect and check the correction before delivery.

At first glance, identify the object, the purpose of the work and the supported result in that order. Give a direct fact directly. For a report, use the requested audience, purpose, stage, scope and medium. A project may choose several forms. Use its adopted example for this use or inspect applicable reporting guidance through Knowledge Search before drafting. Compare what each alternative shows, needs and omits. Keep trials separate from adopted choices. Preserve mandatory forms and the owner's wording.

Explain each result where the reader encounters it. Keep the condition, supporting observation, consequence, uncertainty and next check together when relevant. Group equivalent observations and keep distinct locations and exceptions. Use a trace, diagram, source passage or measured value when it helps locate a claim. Never require a particular illustration across domains. Keep report prose independent of the order of storage fields.

## Render supplied report records

Use the typed report renderer when the task supplies structured result, progress, decision, inspection or diagnostic records. Send the original request, selected `view`, section kinds, structured data and requested fields to `eng_sk report --view markdown`. Use `--view json` when the caller needs section gaps and draft-review checks. Keep direct discussion answers direct; a report renderer handles supplied records and does not perform an implicit source lookup.

Pass the applicable compact response as `writer_response` when it contains `writing_context`. The report command uses those fields for presentation and preserves explicit report inputs. Supply inspected evidence for every finding.

Put each supplied conflict notice before the result it qualifies. Keep its alternatives, receipt IDs, selection or unresolved state, rule, work state and correction command. Keep the notice when report filters hide fields or cap references. Do not claim host display or treat acknowledgment as resolution.

Keep evidence pins and material uncertainty with the claims they support. Use `required_lookup` only when a report section depends on an identified source. Retrieve that source in the authorized Knowledge Search workflow, read the exact provision and pass its matching pin as evidence. When the report blocks one section for missing evidence, keep the gap and render independent sections. Do not infer a physical verdict from a measurement, a visibility rule or a rendered status field.

## Deliver a checked execution-status table

Apply the [Engineering Format execution-status procedure](../engineering-format/SKILL.md#check-and-deliver-execution-status) when the author requests execution status or the answer includes a task status table. Read the applicable response's `period` and `execution_status` fields from the prompt hook or use the original request and project rules when the hook omits them. Verify the plan revision or independent task list before composing task rows. Verify work states against receipts for the same scope. Correct the reported row defects, then place the checked Markdown table in the reply and keep the requested explanation. Name missing receipts and unknown coverage. Use the current verified source to recover the affected rows.

## Draft and review in English

When the client has not installed `engineering-controlled-language` and cannot resolve it from a verified project binding, use this standalone fallback:

1. Answer the requested deliverable in its requested mode and scope. Name the component, action, condition and result.
2. Trace material claims to evidence at the same scope. Preserve source locators, revisions, quantities, units, dependencies, action order, significant negation, executable syntax and exact quotations.
3. Distinguish source claims, observations, assumptions, calculations, recommendations, owner decisions and executed actions.
4. Use literal, active English. Define terms needed to understand the answer. Preserve requested structure, fields, numbering and units.
5. Keep authorization with the owner. A persona-only request waits without a review. Do not add a lookup or action outside the request.
6. The outer Writing skill owns the request and revision and performs one bounded review of the rendered answer. Match every requested deliverable to the passage that supplies it. Review routine replies in context; nested skills contribute to the same review.

## Format the content

1. Give each subject a numbered heading when several subjects need explanation. Put the number and bold title on one line. Leave exactly two empty lines before every numbered title, including the first title after a Markdown heading, and exactly one empty line between the numbered title and its body.
2. Put each enumerated fact, action or option on its own list line. Nest details under the point they support.
3. Split enumerations buried in sentences, paragraphs or table cells into visible lists. Use short prose for a single explanation.
4. Choose tables and lists according to Communication review. Use cells for comparable fields and put detailed reasoning with its own numbered item.
5. Preserve every in-scope detail when revising format. Keep the existing order and identifiers where they carry meaning.
6. Use **Why** for the reason an action is needed. State the decision, requirement or problem that makes it necessary.
7. Introduce every list according to Communication review. A label line does not replace the required sentence.
8. Explain an item with new sentences, with no copy of the file text: what exists, what changes, what follows, and one example. Quote only the line under discussion from a file that the reader has. For a change of a text or a format, show the line before and after the change.
9. Keep the format of the last reply that the project owner accepted. On a request to resend, resend the complete text.

## Write a plan or proposal

Start with the result that the user can see or use. The first step delivers a part of it. The user looks at it before the next steps start, unless the user authorized those steps. A plan is a list of the work. Write no history: no earlier plan, no removed point, no answered question, and no account of who said, did or measured something.

Apply the minimum work, maximum impact principle.

- Define the exact problem and requested result.
- Include only the actions necessary to achieve that result.
- Reuse existing implementations, tools, evidence and tests.
- Select the smallest sufficient set of verification steps.
- Remove unnecessary steps, dependencies and assignments.
- Record additional findings as bug candidates.
- Never expand the plan because of an additional finding.

Give each proposal subject a numbered heading using the two-empty-line rule in “Format the content”. Under it, use these six unnumbered field headings in this order: What, Why, Goal, Inputs, How, Expected output. Leave one blank line before and after each unnumbered field heading. Do not apply numbered-title spacing to unnumbered field headings. Leave a field empty when no content exists for it.

**What**

Say in the first sentence what the item is about. Then name what is wrong and what is incomplete today, when the item changes a present part.

**Why**

Give the reason in one sentence.

**Goal**

List in words what must be true at the end.

**Inputs**

Identify each required record, artifact revision or condition. Say what evidence to extract from each. Give multiple inputs their own numbered lines. List each source type with its format, and add a line for other sources.

**How**

Give the steps in dependency order, one numbered action per line. State what must be compared, measured, reviewed or decided.

**Expected output**

Name the deliverable and the check that establishes completion. State what each materially different outcome would mean. Give multiple outputs or checks their own numbered lines. State the format of each output. Name the change that each test proves. Run a test once for one state of the files, and give later agents its command, result and output path. For the look of a screen, the view of the user is the check.

Keep proposals separate from decisions of the project owner and from executed work. Follow the applicable execution authorization before taking any planned action.

1. Use the owning project's plan format. For a revision, change the affected points in place and preserve the order, wording and assignments of unaffected points. Write an answer of the project owner into the item that it changes, and remove the question.
2. Use one agent. Add an agent for a different output that can be ready at the same time, or for a check that the user or a project rule asks for. Give no other question to two agents. For each delegated action, specify the role, requested model, exact instructions, inputs, output location and verification method. For an independent concept assignment, supply requirements and leave the solution choice to the assignee. Report the actual model identity when available.
3. Check completed work before assigning another iteration. If an item stalls, follow the project's failure procedure and advance an independent item only when its work and dependencies permit it.
4. Title each plan item with its actor, its action and its object, for example "Extracting tables from the supplier PDF files with one agent".
5. Present an order of steps as an assumption until a dependency analysis exists. Name the analysis that supports the order.
6. Describe a procedure that runs once per item as a loop: steps, inputs, outputs, the conditions that select a different step, and the steps that run in parallel.
7. After a correction of one item, recheck every item of the plan for the same cause.
8. Search the functions, the project log and the earlier plans first: `eng_sk recall "WHAT IT DOES" --source helpers`. Name in **Inputs** each part that the item uses or changes, with file and function. Write each program that the planning needs into `_local/tools/` and commit it there.
9. Use the design, the tools and the file formats that the project owner stated. Add an intermediate file, a step, a tool or a format only for a named need, and name the need.
10. Give the agent count. Give the estimated tokens when a measured use exists. When an item uses twice its estimate without a usable part, deliver what works, log the cause, report the rest and go on with the next item.
11. Before the first delivery, read the new items once more only to remove items.

## Write a brief for delegated work

Pass the existing task or request reference, its current revision and only the changed decision to the worker. Use these fields when the caller can resolve them:

1. State the explicit authority, work type, scope and stop condition. Assign only the work necessary to produce the requested result. Specify the minimum sufficient verification. Record additional findings as bug candidates. Never investigate, implement or delegate additional work outside the assignment.
2. Name the exact inputs, permitted paths, output contract and required source references. Pass one authorized source locator when the worker can resolve it; inline a short fact when a fetch costs more.
3. Carry current project instructions, applicable route obligations and tool or environment constraints. Do not treat parent conversation, an earlier-session receipt or a digest string as delivery evidence.
4. Require the result, evidence locator, unresolved input, and checks actually run. State a retry only when its input changes. Start no action without its authority. When a dependency blocks one part, try another way, finish the other parts and name the blocked one.

Make each brief with `eng_sk delegate`, also for research and planning. The assignment includes the instructions and obligations for the work. For a helper lookup, put `helpers` in `evidence_lookup.sources`. For research, include `documents` in the same list. The [delegation procedure](../../docs/harness.md#delegate-a-part-of-a-request-and-check-the-return) explains how to check each candidate reference. Write a missing general rule into the project instructions. Keep the `receipt`, and send only the `assignment`. Run `eng_sk delegate --check` on the return before you use its result.

Do not repeat unchanged task history. For a script-determined next action, run the script instead of creating a worker handoff.

## Write research findings or an engineering report

1. Name the system and the question under review. Give the main result and action next. For each finding, name the affected part and its function before the result or proposal. Use the project’s headings or submission form. Keep machine status codes out of reader headings.
2. Explain the method, its limits, the alternatives and the reasons for the recommendation. Include relevant earlier techniques and rejected options. Identify the missing fact and the exact check when the evidence supports only a correction principle.
3. Keep quantities with their units and operating conditions. Identify the configuration, revision and comparison basis where they affect the result.
4. Distinguish quotations, paraphrases, observations, calculations, assumptions, inferences, recommendations, owner decisions and verified effects. Preserve source spelling and units. Give the recorded reason for a decision. Label a later explanation as an inference.
5. Cite each source beside its claim. End a technical report with the sources, including author or issuer, title, edition, date, location and link where available. Identify missing source details. Link detailed calculations when the reader needs them.
6. In a status summary, report current work in scope. Place observed status with the relevant item and state the result of its check where available.
7. Show the complete requested findings together. Preserve the requested table columns, order, filters and units. Pair codes with readable component names.
8. Derive a progress count from identifiable items in the stated scope. Count each item once under the stated criterion. Report a failed check beside the affected item and determine the item's status from its completion criteria.
9. Distinguish completed work, checks that required no change and unfinished work. Name the file or the check for each. Adapt the form to the reader and task.

## Check before delivery

For a review of an existing plan, use [Review an existing plan](references/plan-review.md).

Use [Communication review](../engineering-controlled-language/references/communication-review.md) when drafting or reviewing an answer or document. Apply the same procedure to plan reviews and to every message the prompt hook generates. Review each item once in context. Correct each defect and check the correction before delivery.

1. Compare the output with the request and its source material. Restore relevant facts, actions, inputs, conditions, alternatives and checks lost during editing.
2. Scan paragraphs and table cells for hidden lists. Split them into numbered items or subitems.
3. Check that the reader can identify what each point covers and why it belongs. For proposed work, check that the reader can identify what to do, how to do it and what establishes completion.
4. When a record cannot support a conclusion, state the evidence gap beside the affected claim. When an ambiguity blocks the requested action, ask about that point before proceeding.
5. Check the response and any actions taken against every applicable instruction in `AGENTS.md` before sending.
6. Edit prose one section at a time, without a batch script. Read each section back and check it against every rule of the project instructions before the next section.
7. After a correction, search the whole document for the same defect and fix each occurrence.

Start each decision with its subject, intention and result. Select detail for the audience and discipline. Distinguish source evidence, inference, measured change and demonstrated benefit. Keep costs and timing unavailable when their starting event or allocation lacks proof.
