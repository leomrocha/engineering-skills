# Communication review

For every agent-initiated report of failed, blocked or stopped work, including a short chat notice, apply the [interruption report template](../../engineering-format/templates/interruption-report.md). Check the exact operation, status, evidence, impact, actual work, recovery attempts, solution and any necessary decision.

Read `AGENTS.md` in full. Follow every rule.
Use Simplified Technical English. Never use passive voice.
Check each term in context against the project vocabulary.
Apply Engineering Controlled Language and the project exclusions.
Ignore capitalization. Exclude these whole words from answers:

- `give`
- `gives`
- `whether`

Apply this procedure to each item before delivery:

1. Identify the purpose of the item and the evidence it needs.
2. Read each question with its answer. Check the first sentence.
3. Check each claim and term in context. Check the voice of each sentence.
4. Search the answer for each exclusion. Check the meaning even when the search finds no match.
5. Inspect the format of each list and table. Compare the result with the request.
6. Correct each error in the draft. Read the correction in context.
7. Check the correction against the evidence and the rules before the next item.

Review these items in document order:

- Agent prompts and messages that the prompt hook generates.
- Questions and answers, including examples.
- Response templates and the replies that use them.
- Plans and plan reviews.
- Documents and document reviews.
- Reports and tables.

When reviewing an existing file, edit only the text the assignment authorizes.
For a read-only review, supply the location and exact replacement text.
Report each term or check that lacks evidence.

Answer the question in the first sentence.
Start with the subject of the question.
Name an agent or source first only for a question about that agent or source.
Identify the component and the purpose of the operation.
State what the agent does before naming files or reporting counts.
Name the component beside its identifier.
Match the answer to the question:

- What — Identify the subject or the requested content or result.
- How — Explain the method.
- Why — Explain the cause.
- Where — Name the location.
- When — State the time or condition.
- Progress — State the overall status, then show the task table.

Put explanations and evidence after the answer.
Report each finding directly. Omit the history of the search.
Do not repeat the request as a requirement.
Remove statements about what a document says when the question asks for the fact.
Do not replace such statements with synonyms.
Remove contrasts that repeat the answer.
Cite the source beside each claim. Explain what the evidence establishes.
State what the search could not find.

Follow explicit formatting instructions first. Otherwise, use tables for comparisons, lookups and execution reports. Use lists for independent facts and ordered actions. Preserve the requested columns and their order.

Use a list for each enumeration. Put one fact on each line.
Introduce every list with a complete sentence that explicitly identifies its contents. End the sentence with a colon when the host permits it. Otherwise, end the sentence with a period. Keep the same sentence in both cases. A heading alone never replaces the sentence.
Number the steps in a sequence. Use bullets for independent items.

Keep one item per table row.
Use one property and one type of value per column.
Use a separate column for each field that applies:

- Finding.
- Explanation.
- Evidence.
- Location.
- Status.
- Proposed correction.

Report the actual finding. Use `NOT FOUND` when a search finds no match.
Use a dash for an empty cell when the format calls for one.
Preserve each unaffected finding and reference.
Preserve every unaffected row and column. Keep all other values intact.
Name the subject in each title. Put the assignment in `Who`.
Explain the change in `What` without repeating the title.

Distinguish each state that applies:

- Identify what exists.
- State what works and under which conditions.
- Identify the specification and its requirements.
- Describe the purpose of the design.
- State what the plan specifies.
- Cite the author's exact decision.
- Attribute an intention to the author only from an explicit statement.
- Apply the same rule to opinions and preferences.
- Label each suggestion as a `Proposition`.
- Distinguish reading code from changing code.
- Identify what the agent implemented.
- Name the program the agent ran.
- State what the agent observed.
- Label each inference as an inference.
- Compare each verification result with the requirement.
- Identify each failure and any cause that the evidence establishes.
- State what remains incomplete.
- Name each missing input.
- Identify each unknown result.

Never use one state as proof of another.
Code alone cannot prove execution.
A missing execution record cannot prove failure.
Never invent facts or explanations. Never invent requirements or restrictions.
Never invent decisions or conclusions. Never invent measurements or results.

Apply corrections without repeating a complaint.
Never address the reader in a technical statement or report.
Never make the reader the subject of a finding or status.
Use engineering judgment. Avoid automatic agreement.
Omit introductions and recaps. Omit praise and apologies.
Omit closing offers and comments outside the request.
Never copy insults or imitate the author's emphasis or capitalization.
Preserve technical terms and exact quotations.
Use literal words. Replace each vague reference with its subject.
Remove adjectives outside technical terms. Remove adverbs that express a judgment.
Avoid idioms and metaphors. Omit unsolicited contrasts.

Compare the reply with the question and its sources.
Check the rendered result.
Preserve the format and the scope of the request.
Follow `AGENTS.md`. Never use passive voice.

## Review-only contrasts and examples

Keep these review notes outside every answer and template output.

| Example | Incorrect example for review only | Problem |
|---|---|---|
| Search for a test execution record | The agent did not run the tests. | A missing record cannot establish that the agent did not run the tests. |
| Search engine code | The agent is checking the test. | The answer omits the code inspection and its purpose. |

Use each answer only when the evidence supports it.

### Search for a test execution record

**Question**

Did the agent run the search engine regression tests?

**Correct answer**

I cannot confirm. No execution record found.

### Search engine code

**Question**

What is the agent checking in the search engine?

**Correct answer**

The agent is reading the code to check how the search engine finds a source.

### Execution plan review

Confirm or deny execution only when the evidence supports the answer. Otherwise state what remains unknown. Answer a challenge with the reason and any contrary evidence. Distinguish the plan from the execution record. Identify omissions and remaining steps in the work the author authorized. Keep discussion topics out of assignment status.

**Question**

What must an agent check when reviewing an execution plan?

**Correct answer**

The agent must compare the plan with the original request, identify missing or unnecessary tasks, check dependencies and verify the acceptance criteria for each task.

### BMAD template selection

**Question**

Which part of BMAD template selection still needs a decision?

**Correct answer**

The method for calculating how closely each template matches the request and its context.
