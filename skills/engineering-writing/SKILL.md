---
name: engineering-writing
description: Write or revise engineering plans, proposals, research findings, reports, summaries, and technical replies using complete numbered items with evidence, reasons, actions, and methods.
---

[Controlled-language operator workflows](../../docs/controlled-language.md).

# Engineering writing

Use across engineering personas when the task calls for a plan, technical explanation, research report, status summary or revision of any of these. Apply it in chat and in documents. Read each applicable `AGENTS.md` in full. Use the requested scope, available project records and any accepted example as inputs.

Select `engineering-controlled-language` by installed skill ID. If the client did not install it and the project has a verified runtime binding, resolve that ID from the project root with `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py resolve engineering-controlled-language`. Otherwise use the embedded procedure below. Apply the format and evidence checks in this skill as part of the same review.

## Draft and review in English

1. Put the requested result or engineering judgment first. Identify the component, action, condition and result. Keep the requested mode and limit a correction to its stated scope. Answer communication-only requests about communication.
2. Check material claims against evidence at the same scope. Attribute specifications to their sources, executed actions to receipts and owner decisions to explicit instructions. Give the evidence and trade-off that affect the judgment. Use the proposition label for an actual proposition. Preserve consequential disagreement when the evidence supports it.
3. Resolve the meaning and part of speech of a doubtful word in its sentence. Ground a technical noun or verb in the applicable discipline or evidence. Preserve identifiers, quantities, units, dependencies, action order, significant negation, literal values, executable syntax and exact quotations, including quotations in other languages.
4. The outer skill owns the request and deliverable revision. Writing, Discussion and Format reuse that owner. A persona-only selection waits without a review. The owner performs one bounded review of the rendered answer. For a routine reply, perform that review in context. Nested skills contribute to the same review.
   1. Match each requested deliverable to the passage that supplies it. When reconciling records, tell the reader where to record the source location for each unmatched item. For a verification, compare the value and unit with the cited requirement and state which result fails. When assessing an unmeasured process, identify the start and end events, the record used for each total and the event counted once per cycle. A request limited to scope or one recorded value receives that scope or value.
   2. Trace each consequential claim to evidence covering the same component, operation and conditions. Supply the source locator for each discrepancy that needs verification. Describe each component’s permitted actions and limits when these determine how a procedure works. Distinguish the duration of a measured command from the duration of the entire process. For an audit, report the finding from the artifact and its source. State an approval requirement only when its governing source applies to the request.
   3. Compare the rendered structure with the requested numbering, item boundaries, field order and units. Use the existing checker for explicit structure or protected text when needed.
5. Correct omissions, unsupported claims and format errors together. Recheck the affected passages and deliver the answer.

## Format the content

1. Give each subject a numbered heading when several subjects need explanation.
2. Put each enumerated fact, action or option on its own list line. Nest details under the point they support.
3. Split enumerations buried in sentences, paragraphs or table cells into visible lists. Use short prose for a single explanation.
4. Use tables only when requested. Use cells for comparable fields and put detailed reasoning with its own numbered item.
5. Preserve every in-scope detail when revising format. Keep the existing order and identifiers where they carry meaning.
6. Use **Why** for the reason an action is needed. State the decision, requirement or problem that makes it necessary.
7. Put a label line before each list. The label names the content of the list.
8. Explain an item with new sentences: what exists, what changes, what follows, and one example. Quote only the line under discussion from a file that the reader has. For a change of a text or a format, show the line before and after the change.
9. Keep the format of the last accepted reply. On a request to resend, resend the complete text.

## Write a plan or proposal

Give each proposal subject a numbered heading. Under it, use the six unnumbered field headings shown below, in order. Leave a blank line before and after each field heading. Leave a field empty when no content exists for it.

**What**

State the problem or the work product in the first sentence. List every subject that the item covers. A split of the item is a decision of the project owner.

**Why**

Explain why the work is needed and what decision or dependency it supports.

**Goal**

State the observable result that ends the work. Keep the Goal separate from the Why.

**Inputs**

Identify each required record, artifact revision or condition. Say what evidence to extract from each. Give multiple inputs their own numbered lines. List each source type with its format, and add a line for other sources.

**How**

Give the steps in dependency order, one numbered action per line. State what must be compared, measured, reviewed or decided.

**Expected output**

Name the deliverable and the check that establishes completion. State what each materially different outcome would mean. Give multiple outputs or checks their own numbered lines. State the format of each output.

Keep proposals separate from author decisions and executed work. Follow the applicable execution authorization before taking any planned action.

1. Use the owning project's plan format. For a revision, change the affected points in place and preserve the order, wording and assignments of unaffected points.
2. For each delegated action, specify the role, requested model, exact instructions, inputs, output location and verification method. For an independent concept assignment, supply requirements and leave the solution choice to the assignee. Report the actual model identity when available.
3. Check completed work before assigning another iteration. If an item stalls, follow the project's failure procedure and advance an independent item only when its work and dependencies permit it.
4. Title each plan item with its actor, its action and its object, for example "Extracting tables from the supplier PDF files with one agent".
5. Present an order of steps as an assumption until a dependency analysis exists. Name the analysis that supports the order.
6. Describe a repeated procedure as a loop: steps, inputs, outputs, cases and parallel work.
7. After a correction of one item, recheck every item of the plan for the same cause.
8. Describe the current state first, in its own section, with file and line for each observation. Give each proposition against that state in a second section, under the label "Proposition".
9. Use the form that the project owner stated. Add an intermediate file, a step, a tool or a format only for a named need, and name the need.

## Write a brief for delegated work

A brief is the text that assigns work to an agent or a workflow. Check each brief against this list before launch:

1. State the authorization word and the scope it covers.
2. State the purpose of the run: a plan, a review or an execution.
3. Give the search command or the criteria that find every target. A file list from an earlier search is an example and never the scope.
4. Name every input path and output path explicitly. Pass each data file as an explicit argument.
5. Give each agent the same complete inputs and scope. Split the work only on request of the project owner.
6. State each decision of the project owner that the work depends on, and the order of dependent work.
7. State which rules apply to the product and which rules apply only to the local run.
8. Store each agent prompt as a tracked project file and name its path.
9. Use the environment and the tools that the project declares. Code calls only libraries of that environment. Agents install nothing.
10. Run tests in the foreground to the end, and report the result.
11. Assign a writer, a reviewer and a fixer for code. Use the model that the project owner names.
12. Give a failed task a retry only with a changed input, for example a smaller window or added context. Name the change.
13. Before launch, check that every input of the run exists. Stop and report a missing input.
14. Require a report in three sections: done, checked with no change needed, not done.

## Write research findings or an engineering report

1. Lead with the answer or finding. Give each finding its own numbered item with a named subject and result.
2. Put method, evidence and interpretation on their own lines when each needs explanation. State how any proposed action follows from the finding.
3. Keep quantities with their units and operating conditions. Identify the configuration, revision and comparison basis where they affect the result.
4. Identify whether evidence comes from an observation, a source claim, a calculation or an assumption. Distinguish documented procedures, work actually performed and measured outcomes.
5. Put the source link with the item it supports. Include the document title and the page, section or figure needed to locate the evidence.
6. In a status summary, report current work in scope. Place observed status with the relevant item and state the result of its check where available.
7. Show the complete requested findings together. Preserve the requested table columns, order, filters and units. Pair codes with readable component names.
8. Derive a progress count from identifiable items in the stated scope. Count each item once under the stated criterion. Report a failed check beside the affected item and determine the item's status from its completion criteria.
9. Report executed work in three sections: done, checked with no change needed, not done. Name the file or the check for each item.

## Check before delivery

1. Compare the output with the request and its source material. Restore relevant facts, actions, inputs, conditions, alternatives and checks lost during editing.
2. Scan paragraphs and table cells for hidden lists. Split them into numbered items or subitems.
3. Check that the reader can identify what each point covers and why it belongs. For proposed work, check that the reader can identify what to do, how to do it and what establishes completion.
4. When a record cannot support a conclusion, state the evidence gap beside the affected claim. When an ambiguity blocks the requested action, ask about that point before proceeding.
5. Check the response and any actions taken against every applicable instruction in `AGENTS.md` before sending.
6. Edit prose one section at a time, without a batch script. Read each section back and check it against every rule of the project instructions before the next section.
7. After a correction, search the whole document for the same defect and fix each occurrence.
