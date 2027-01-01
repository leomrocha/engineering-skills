---
title: 'Engineering Skills review prompts, replies and document templates'
type: feature
ticket: ''
created: ''
status: draft
baseline_revision: ''
route: ''
route_source: ''
risk: ''
review: ''
review_source: ''
lenses_ran: []
review_loop_iteration: 0
context:
  - ../../AGENTS.md
---

This document shows one example of an acceptable execution plan.

[Go to Tasks & Acceptance](#tasks--acceptance) · Message and document examples (private working input)

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A reply can omit a finding, hide what an agent did or change an entire table when the author corrects one cell.

**Approach:** Agents first get a plan-review prompt (`1a`), a rule for answering questions (`1b`), a report correction example (`1c`) and two BMAD document guides (`1d`). Each becomes usable on the next matching request. If failures recur, the technical worker compares examples (`1e`) and changes only the part that fails to interpret the message (`2`), choose a response (`3`) or deliver the instructions (`4`).

## Boundaries & Constraints

**Always:** During development, the clerical worker refreshes only consumers that need new files (`B`). The coordinator records each review once and traces recurring failures through DreamOn at an authorized wave boundary (`C`).

**Never:** A plan, classifier, template or observation grants no authority to act. Agents keep automatic full DreamOn runs off. They preserve all eligible inputs and active assignments. They use local BMAD content without another adoption study, installation or remote retrieval.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| `1c` | Correction | The author changes one cell | The writer preserves every other character | The writer names a missing revision and retains known facts |
| `1d` | Missing companion | One guide lacks its rubric | The other guide and ordinary replies still work | The technical worker restores the matching revision |
| `2` | Timeout | The worker returns partial coverage | Rules preserve restrictions and the final clause | The caller reports missing spans and the exact continuation |
| `3` | Conflict | Two choices tie or contradict a decision | The writer retains alternatives and facts | The agent asks only if the distinction changes the result |
| `4` | Second turn | The previous disclosure expires | The writer verifies the prior answer independently | The writer withholds only the dependent change |

</frozen-after-approval>

## Code Map

- [Writing](../../skills/engineering-writing/SKILL.md) and [Format](../../skills/engineering-format/SKILL.md) supply the instructions, document guides and report formats.
- Message case plan (private working input), [request analysis](../../harness/requests.py) and [model settings](../../harness/local_models.py) connect examples to the interpretation.
- [Hook entry](../../harness/cli.py), [routing](../../harness/operations.py), [report choice](../../harness/comparison.py) and [disclosure](../../harness/disclosure.py) connect the request to the writer.
- [Native installer](../../installers/native/README.md), [project upgrade](../../installers/multiclient/README.md), [reported work](../../harness/reported_work.py) and [DreamOn](../../docs/dreamon-effects.md) supply activation and evidence.

## Tasks & Acceptance

**Execution:**

**Who**

Proposition for assignments. The coordinator handles discussion, defines scope in step 1 and checks returns in step 4. The assigned worker preserves the baseline in step 2 and verifies the change in step 3. Assign one worker per task. Assign the clerical role to clerical work, the technical role to technical edits and checks, and a specialist role only for a specific technical problem that requires it. Give the clerical role an execution assignment with the exact write permissions the task needs. The [read-only runtime role](../../docs/pi-workers.md) cannot edit source. When only that role exists, give the technical role the source edit. Record the actual model separately. No measurement supports a token estimate.

**Order.** Start development with `1a`, then `1b`, `1c` and `1d`. Check each change before the next one. Use each result immediately without waiting for a real example of another type. Run `1e` only for recurring failures. Use its evidence to select the applicable part of `2–4`. Only context-dependent ranking needs `2`. Delivery checks can use an existing route. Keep independent authorized work moving if a dependency fails. Parallel dispatch requires explicit authority.

**Procedure for each assignment**


1. **Defining the task, authority, permitted files and checks**

   Apply [project instructions](../../AGENTS.md), [project direction](../../engineering-skills-direction.md) and [Engineering Router](../../skills/engineering-router/SKILL.md) through the project binding. Check existing work, local knowledge, helpers and permissions. Use Engineering Writing for documents, Engineering Format for reports and [Software Engineering](../../skills/software-engineering/SKILL.md) for code. Use `eng_sk delegate` with the task, revision, exact authority, actor, inputs, writable paths, exclusions, evidence, checks and stop condition. Keep the receipt and send the assignment. Use a named chat return for a review.


2. **Preserving the baseline revision and checkpoint**

   Verify authority before each effect. Record the baseline revision and checkpoint before each authorized tracked change. Before writing a function or program, run `.venv/bin/python -B scripts/eng_sk.py recall "WHAT IT DOES" --source helpers` with the actual operation. For each file state, run each applicable check once and pass its command, result and private evidence path under `tmp/` to the next worker.


3. **Checking the change, documentation and package**

   Update affected guidance, instructions and diagrams in the same batch or explain why each still applies. For skill edits refresh `contracts/route-sections.json` and `engineering-package.json` and check the package as described under Verification. Report each failed check separately. Preserve prior outputs. Retry only after the relevant input changes. Record other defects in `_local/bug-candidates.md` with component, location, observation, consequences and available evidence. Keep their investigation outside the task.


4. **Verifying the return, commit and activation evidence**

   Check the return with `eng_sk delegate --check` and compare the actual passages and effects with the task. Record start, completion or blockage. For authorized tracked batches, review the staged paths and diff, commit the verified result locally and report the hash and subject. Preserve unrelated work. Apply `B` before dependent use and `C` when a review occurs. Neither an assignment receipt nor a successful check establishes author acceptance.


- [ ] **1a. Adding a reusable prompt for reviewing an existing plan**

  **What**

  Two steps can mention the same test. One may reuse its result, while the other may run it again on unchanged files. The prompt in `skills/engineering-writing/references/plan-review.md` asks for the inputs, revision and effects of each step. The review can then identify the extra run without removing a necessary reference to the test.

  **Who**

  The clerical worker copies the prompt, stores the shared communication review procedure and links both files. The coordinator identifies the plan and supplies the prompt and procedure to the reviewer.

  **Why**

  Reviewers need a way to catch missing work, duplicate actions and instructions that fail at delivery.

  **Goal**

  The next reviewer can identify every finding, consequence, source and minimum correction without writing a new review brief.

  **Inputs**


  1. **Locating the existing review instruction in Engineering Writing**

     Use `Check before delivery` in `skills/engineering-writing/SKILL.md` and the following exact prompt.

     ```text
     Review an existing plan

     Read AGENTS.md in full. Follow every rule. Use Simplified Technical English
     and the vocabulary that the project approves. Never use passive voice.

     Check that the plan can produce the result the author requested.
     Use only the plan revision and sources that the assignment permits.
     Check which edits the assignment authorizes. Leave all other text intact.
     Do not run the plan, start other work or assign work.

     Follow these steps in order:


     1. **Identify the request and its limits**

        Compare the original request with the scope of the review.
        Identify the plan revision, applicable instructions and permitted sources.
        State each check and its source before inspecting the plan.
        Distinguish requirements from decisions and permissions.
        Separate assumptions from examples. Identify each proposition.
        List each question that still needs an answer.


     2. **Check every plan item**

        Follow AGENTS.md in full. Never use passive voice.
        Keep each item number. Check the prerequisites and recurring duties.
        Examine design choices. Review all examples and appendices.
        Match each action to a requirement and a result.
        Identify completed work, missing steps and work outside the request.
        Check the source of each restriction or dependency.
        Identify each approval step that lacks a requirement.
        Before reporting duplicate work, compare the inputs and revisions.
        Compare the effects of the steps.
        Identify procedures and tools that can serve the same purpose.
        Reuse evidence and checks when the inputs still match.
        Compare implementation costs. Include verification and maintenance.
        Check the order of work. Identify conflicts between steps.
        Name the independent actions that could run in parallel.
        This review grants no permission to start those actions.

        **Check the wording of each reply and document**

        Use [Communication review](../../engineering-controlled-language/references/communication-review.md).
        In every plan review, record the location of each item in this list:

        - Questions and answers, including examples.
        - Response templates and their rules.
        - Reports and documents that users will read.
        - Messages that the prompt hook generates.
        - Lists and tables in these items.

        Exclude all other material from this vocabulary check.
        Leave development instructions and verification notes intact.
        Keep code and BMAD originals intact.
        Apply the additional wording rules through Engineering Skills guidance.
        Preserve each example that the author specifies word for word.

        Review each item in document order. Identify its purpose and evidence.
        Read the question with the answer.
        The first sentence must name the subject and answer the question.
        Check that the answer matches the type of question in Communication review.
        For progress, check the overall status first, then the task table.
        Name an agent or source first only for a question about that subject.
        Reject repeated premises and contrasts that add no information.
        Check the meaning again after each change of wording.
        Apply AGENTS.md and Engineering Controlled Language to each sentence.
        Use Simplified Technical English. Never use passive voice.
        Check each term in context against the project vocabulary and exclusions.
        Ignore case when searching answers for these whole words:

        - `give`
        - `gives`
        - `whether`

        Remove every match from the answer. Check each claim against its source.
        Each list needs a sentence inside the answer that ends with a colon.
        Number steps in order. Use bullets for independent items.
        Check each line for one fact.
        Use tables for comparisons and lookups. Keep one item per row.
        Check each column for one property and one type of value.
        Separate findings from explanations. Separate evidence from locations.
        Keep each status and proposed correction in its own column.
        Report the actual finding. Use NOT FOUND when a search finds no match.
        Use a dash for an empty cell when the format calls for one.
        Check titles against the subject. Check each assignment in Who.
        Check that What explains the change without repeating the title.

        Identify each problem and its location. Write the exact replacement.
        When the assignment authorizes edits, apply each correction in place.
        For a read-only review, supply the replacement without editing the plan.
        Read the correction in context. Verify the meaning and format.
        Recheck the vocabulary and voice. Record the result before the next item.
        Identify each term or check that lacks evidence.
        Report only the checks that ran and the results they support.


     3. **Trace the result**

        Trace the request through each applicable step:

        1. Check permission for the operation.
        2. Identify the selection method.
        3. Verify the installation.
        4. Check activation.
        5. Check actual use.
        6. Examine the result that reaches the user.

        Trace a failure. Check which independent operations can continue.
        Trace recovery.
        For a correction, trace the next request to the exact earlier answer.
        Distinguish what exists from what works and under which conditions.
        Check what the specification requires, what the design intends,
        what the plan specifies and what the author explicitly decided.
        Distinguish each agent's proposition from the change the agent made.
        Distinguish reading code from changing code or running a program.
        Separate execution from verification and observation from inference.
        Never use one state as proof of another.
        Check each example against its source and the requested format.


     4. **Report and verify the findings**

        State the subject and finding first. Name the affected operation.
        Explain the consequence and cite the exact source location.
        Specify the minimum correction. Consider removal or reuse first.
        Label each suggestion as a Proposition. Report every failure.
        State the cause only when evidence establishes it.
        Identify incomplete work, missing evidence and unknown results.
        Distinguish a defect from an uncertainty. Name the check that
        could resolve the uncertainty.
        Use these columns unless the author requests another format.

        Plan point | Finding | Explanation | Consequence | Required change | Evidence | Source | Location | Status

        Compare the report with every plan item and original requirement.
        Use Communication review on the report. Preserve all findings and references.
        State the scope of each check
        and any limits on the evidence. Return the report through the channel
        that the assignment names.

     Check the report against AGENTS.md in full. Use Simplified Technical
     English. Never use passive voice.
     ```


  2. **Specifying the plan revision, decisions and review scope**

     For the next authorized review, supply the plan path and revision, original request, exact decisions, applicable instructions, permitted sources, exclusions and chat return channel.

  **How**


  1. **Linking the review prompt from the delivery checklist**

     Copy the text inside the fence to `skills/engineering-writing/references/plan-review.md`. Store the procedure and reply rules from `1b` in `skills/engineering-controlled-language/references/communication-review.md` in this same change. Use `Communication review` as the title. Include the vocabulary exclusions, the review sequence and the examples from `1b`. Keep a single copy. Place each incorrect example under `Incorrect example for review only` and its replacement under `Correct answer`. Exclude the incorrect examples and the review notes from any reply or template output.

     Link `[Communication review](references/communication-review.md)` from `Draft and review in English` in `skills/engineering-controlled-language/SKILL.md`. Add the following Markdown line to `Check before delivery` in `skills/engineering-writing/SKILL.md` without changing the instructions for drafting a plan.

     `For a review of an existing plan, use [Review an existing plan](references/plan-review.md).`


  2. **Using the prompt to check for duplicate work**

     On “Which steps in the current plan repeat the same work?”, give the reviewer the current plan identity and the prompt. Supply the text directly if the route cannot resolve the file. Keep edits and execution outside the review.

  **Expected output**

  The clerical worker returns the Markdown prompt and skill link. Compare the prompt line by line and open the link from the package. For the first actual review, the coordinator matches every plan point and duty to the review, checks each cited passage and distinguishes repeated references from repeated operations on the same input revision. Preserve any omitted finding as a review failure under `C`.

  Open the shared procedure from the review prompt and the Controlled Language section in the package. Verify that both links resolve to the same revision. If a link fails, supply the verified procedure directly and report the failed link. Compare the review with the inventory of content that reaches users. Check the first sentence, the exclusions, each list introduction and each table column. Verify that each language finding names the location, the exact replacement and the result of the check in context. For an edit, compare the corrected passage with the original and the assignment scope. For a read-only review, confirm that the plan did not change. Check that the reviewer preserved every exact quotation that the author requires and identified each gap in vocabulary evidence.


- [ ] **1b. Opening direct replies with the operation and its result**

  **What**

  A reply such as “the technical worker is checking the test” can mean that the worker is reading the code or that the test process is running. After `1a`, `Select an opening for the reader` in `skills/engineering-writing/SKILL.md` links to examples that distinguish those cases. When no execution receipt exists, the reply says which action the evidence confirms and which result remains unknown.

  **Who**

  The clerical worker links the skills to the shared procedure. The writer applies it to the next relevant question. The technical worker checks skill selection and routing. The technical worker corrects a missing route only if the existing route omits the procedure.

  **Why**

  Counts and file names alone cannot tell the author whether a test ran or what an agent does.

  **Goal**

  The first sentence answers the actual question and identifies the operation.

  **Inputs**

  The clerical worker uses the reference from `1a`. The writer uses the actual request, task scope, observed worker action and execution evidence for each reply. The technical worker checks `route_skill_ids` and `compact_references` in `scripts/package.py` and the route in `harness/operations.py`. Use the existing section checks in `tests/test_functional_context.py`.

  **How**


  1. **Adding the rule for naming the operation and purpose first**

     Use `[Communication review](../engineering-controlled-language/references/communication-review.md)` in these sections of the skill files:

     - `skills/engineering-writing/SKILL.md` — `Select an opening for the reader` and `Check before delivery`.
     - `skills/engineering-discussion/SKILL.md` — `General engineering practice` and `Check the response before sending`.
     - `skills/engineering-format/SKILL.md` — `Review the rendered record`.
     - `skills/engineering-router/SKILL.md` — the opening instructions for skill selection.

     Keep the drafting instructions that Writing and Discussion use when a reference fails. Keep the route for a persona request without a task unchanged. Add this instruction beside each link:

     “Use Communication review when drafting or reviewing an answer or document. Apply the same procedure to plan reviews and to every message the prompt hook generates. Review each item once in context. Correct each defect and check the correction before delivery.”

     Use the following procedure as the source for the shared reference in `1a`.

     “Read `AGENTS.md` in full. Follow every rule.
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

     Use a list for each enumeration. Put one fact on each line.
     Introduce the list inside the answer with a sentence that explains its contents.
     End that sentence with a colon. Never use a heading in its place.
     Number the steps in a sequence. Use bullets for independent items.

     Use tables for comparisons and lookups. Keep one item per row.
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
     Follow `AGENTS.md`. Never use passive voice.”

     In the reference only, keep these contrasts in a review table. Use the example names to link each error to its correct answer. Keep the table outside every answer.

     | Example | Incorrect example for review only | Problem |
     |---|---|---|
     | Search for a test execution record | The technical worker did not run the tests. | A missing record cannot establish that the technical worker did not run the tests. |
     | Search engine code | The technical worker is checking the test. | The answer omits the code inspection and its purpose. |


  2. **Illustrating missing execution evidence and background work**

     Use each answer only when the evidence supports it.

     **Search for a test execution record**

     **Question**

     Did the technical worker run the search engine regression tests?

     **Answer**

     I cannot confirm. No execution record found.

     **Search engine code**

     **Question**

     What is the technical worker checking in the search engine?

     **Answer**

     The technical worker is reading the code to check how the search engine finds a source.


  3. **Answering the next question from the available evidence**

     Confirm or deny execution only when the evidence supports the answer.
     Otherwise state what remains unknown.
     Answer a challenge with the reason and any contrary evidence.
     Distinguish the plan from the execution record.
     Identify omissions and remaining steps in the work the author authorized.
     Keep discussion topics out of assignment status.

     **Execution plan review**

     **Question**

     What must an agent check when reviewing an execution plan?

     **Answer**

     The agent must compare the plan with the original request, identify missing or unnecessary tasks, check dependencies and verify the acceptance criteria for each task.

     **BMAD template selection**

     **Question**

     Which part of BMAD template selection still needs a decision?

     **Answer**

     The method for calculating how closely each template matches the request and its context.

  **Expected output**

  The clerical worker returns the links and the shared procedure. Compare every example and the next applicable first sentence with the requested fact. Check every claim against the action or receipt. If evidence disappears, identify the missing evidence and keep the answer to every independent question.

  The technical worker checks direct skill selection and the normal compact and full routes. Use the existing `tests/test_functional_context.py` cases and the package checks under `Verification`. Check each applicable request from the procedure, including the hook message itself. Trace the selected skill and section to the reference, then inspect the corrected output. Confirm that the writer reads the procedure before delivery. Record the request, section, reference revision, error and correction. A link alone cannot prove use.

  Confirm that each applicable route supplies the same revision. Check that the writer corrects each review-only example and omits the review notes. Verify that a persona request without a task still waits. In a fixture, break a link and check the fallback in `1a`. Restore the link and retry the affected route. Reuse these results for `1c`, `1d`, `3` and `4` when the inputs match.


- [ ] **1c. Preserving findings and report structure during corrections**

  **What**

  A request to mark one missing result can prompt a rewrite that changes unrelated cells or drops a source. After `1b`, `skills/engineering-format/examples/report-correction.md` shows the same two-row lookup before and after the request. Only the missing finding changes to `NOT FOUND`. The other row still names the decision record’s contents and source.

  **Who**

  The clerical worker adds the example, instruction and link. The writer checks each finding and uses the requested report format.

  **Why**

  Replacing a positive finding with `FOUND` removes the evidence the author requested.

  **Goal**

  The author sees every finding, omission and source in the requested format.

  **Inputs**


  1. **Locating the report review rule and the seven-row comparison**

     Use `Review the rendered record` in `skills/engineering-format/SKILL.md`. Use the [seven-row lookup](discussion-prehook-fill.md#L369) for private comparison only.


  2. **Copying the two-row correction example**

     The example covers only two documents. The source names remain text so the example needs no separate checkout.

     The lookup includes these BMAD templates:

     - `template-decision-record.md`
     - `template-solution-design.md`

     **Original lookup**

     | Subject | Finding | Evidence | Location |
     |---|---|---|---|
     | BMAD template for a chat reply | - | - | - |
     | Reasons for a decision | `Decision drivers` | “The criteria that separated the options” | `template-decision-record.md:45–46` |

     **Requested change**

     “The search found no template for a chat reply. Replace only the dash in the `Finding` cell for that row with `NOT FOUND`.”

     **Lookup after the correction**

     | Subject | Finding | Evidence | Location |
     |---|---|---|---|
     | BMAD template for a chat reply | **NOT FOUND** | - | - |
     | Reasons for a decision | `Decision drivers` | “The criteria that separated the options” | `template-decision-record.md:45–46` |

  **How**


  1. **Linking the example and adding the preservation rule**

     Link `examples/report-correction.md` from the review section. Add “Read `AGENTS.md` in full. Follow every rule.
     Use Simplified Technical English and project terminology.
     Never use passive voice. Use Communication review before delivery.
     Identify the report and its revision. Check the request against the source.
     Keep every finding. State its consequence.
     Report each failure and omission. Name each uncertainty.
     Cite the evidence and explain what it establishes.
     Put one fact on each line of a list.
     Use one property and one type of value per column.
     Keep each finding in its own row.
     Separate evidence from source locations.
     Separate the explanation from the status. Use a separate column for each proposed correction.
     If the author requests a correction, change only that content.
     Keep the order and format. Keep each other finding and its references intact.
     Compare the entire result with the original.
     Name any missing source or revision. Never invent its contents.
     A request to correct a report authorizes no change to the system it describes.”


  2. **Reporting findings, omissions and the three check flags**

     Report the finding for each match.
     Use `NOT FOUND` only when a search finds no match.
     Name each source the search examined.
     Identify each source the search could not access.
     Use a dash for an empty table cell.
     Use `AGENTS.md` to record each flag separately. These conditions apply to the search check:

     - Result — Use `UNDETERMINED` if nobody ran the check.
     - Information — Use `INCOMPLETE` if an input or a record is missing.
     - Validity — Use `NO_DATE_IN_QUESTION` if the question contains no date.

     Name each missing input. Include source dates when available.
     A missing execution record alone cannot prove that a check failed.
     Preserve the flag values in the record.
     Use the display format that the author requests for the answer.

     **BMAD decision record**

     **Question**

     Where does the BMAD decision record list the reasons for a decision?

     **Answer**

     `Decision drivers`.

     **Search check**

     **Question**

     What result can we report if nobody ran the check?

     **Answer**

     I don't know:

     - UNDETERMINED results
     - CHECK NOT RUN
     - INCOMPLETE information
     - VALIDITY: unknown


  3. **Choosing the progress summary or the execution-status tables**

     Read `AGENTS.md` in full. Follow every rule.
     Use Simplified Technical English and project terminology.
     Never use passive voice. Apply Communication review before delivery.

     **Progress report**

     Start a progress report or overview with the overall status for the period.
     Follow the status with a table. Use one row per task.
     Keep the task name and status in separate columns.
     Report problems and solutions when the evidence identifies them.
     Never invent a problem or solution to fill a field.
     Include each of these facts when it affects the result:

     - Work that did not start or that stopped.
     - The effect of each problem.
     - Each uncertainty.
     - Each omission in the report.

     Exclude the task inventory and unrelated backlog.
     Omit introductions and unnecessary counts.
     Omit the history of the agent's actions.
     Do not report the lack of a final result for a check in progress.

     **Plan review progress**

     **Question**

     What progress did the plan review make during this session?

     **Answer**

     The plan is RUNNING:

     | Task | Status |
     |---|---|
     | Comparison with the original request | DONE |
     | Reference verification | RUNNING |

     **Execution status**

     Use the current session unless the author names another period.
     Use one table for all status states. Use exactly these columns:
     `Task ID`, `Name`, `What it is`, `Work done`, `Work todo`, `Problems`, `Model`, `Status`.
     Use the task identifier from the plan in `Task ID`.
     List completed actions and results in `Work done`, including completed steps on a running task.
     List remaining actions in `Work todo`, including work in progress.
     List failures, stalled work or blockers and their known causes in `Problems`.
     Follow the status definitions and vocabulary in `AGENTS.md`.
     Use a dash for an empty cell. State the condition of the work in `Status`.
     Identify the model that did the work. Use `UNKNOWN` if the record lacks its name.
     Use one row for each known error.
     Name the agent for each `READY` assignment.
     Name the dependency for each `WAITING` assignment.
     Report each check result separately from the assignment status.
     Record author acceptance separately.

     | Task ID | Name | What it is | Work done | Work todo | Problems | Model | Status |
     |---|---|---|---|---|---|---|---|
     | `1c` | Plan review | Check of the plan against the request | Compared the plan with the request | Verify references | - | `UNKNOWN` | `RUNNING` |

     Use these examples only when the evidence supports them.
     Compare each result with the record for the period.
     Check that the report identifies each error.
     Check its effect and the action that followed.

  **Expected output**

  The clerical worker returns the Markdown example and skill link. Compare both tables character by character outside the one cell. Check the original seven-row case for every row, column, finding and reference. Confirm that the example uses one table for all status states, has the exact eight columns, and takes each `Task ID` from the plan. On the next audit compare the expected and visible findings individually. On the next correction compare the actual prior and final revisions. If the writer lacks the prior answer, identify the affected change, state the known facts and resume the comparison when the reference returns.

  Verify that Format loads Communication review for a report and a correction. Inspect each column in the rendered output. Match the field name and the check display to the examples. Keep the internal flags intact. Compare the progress status and two-column task table with the example. Check the single execution-status table and its eight columns against the example. Reject any problem or solution without evidence.


- [ ] **1d. Mapping BMAD templates to technical proposals and decision records**

  **What**

  A proposal compares options before a decision. A decision record states the choice and links it to the original decision. Mixing the two can make an option look like an approval. After `1c`, `skills/engineering-format/references/document-guidance.md` matches each document to its BMAD sections and project fields. Readers can distinguish proposed changes from decisions and see when approval evidence is missing.

  **Who**

  The technical worker verifies the source files, prepares both local guides and checks the package and recovery.

  **Why**

  Writers need the original section instructions and review criteria as well as the headings.

  **Goal**

  Writers can prepare either document offline and keep coaching instructions out of the final text.

  **Inputs**


  1. **Verifying BMAD template versions, companions and licence terms**

     Use [BMAD Method](https://github.com/bmad-code-org/BMAD-METHOD/tree/2047f07bc848a1f92fa28790237092cf3d260427/skills/method/bmod-method/doc-templates) at `2047f07bc848a1f92fa28790237092cf3d260427`. Read `template-solution-design.md` (`1.0.0`), `template-decision-record.md` (`1.4.0`), `guidance-method.md`, `rubric-architecture.md` and `rubric-planning.md`. Check each asset’s terms, [licence](https://github.com/bmad-code-org/BMAD-METHOD/blob/2047f07bc848a1f92fa28790237092cf3d260427/LICENSE), [contributors](https://github.com/bmad-code-org/BMAD-METHOD/blob/2047f07bc848a1f92fa28790237092cf3d260427/CONTRIBUTORS.md) and [trademark guidance](https://github.com/bmad-code-org/BMAD-METHOD/blob/2047f07bc848a1f92fa28790237092cf3d260427/TRADEMARK.md) before copying.


  2. **Identifying the existing proposal and decision fields**

     Use `skills/engineering-writing/SKILL.md`, `skills/engineering-format/SKILL.md` and `skills/engineering-format/templates/decision.md`. Keep the five existing dollar-placeholder templates and their renderer intact.

  **How**


  1. **Preserving original BMAD files, notices and digests**

     Copy the five original files and notices into `skills/engineering-format/references/bmad/`. Keep one copy of each shared asset, the MIT licence, Copyright (c) 2025 BMad Code, LLC and contributor attribution. Compare original and local SHA-256 digests. In `document-guidance.md` record the upstream repository, commit, module, paths, IDs, versions, digests including companions, local roles, fields, exceptions and reasons. Use package-relative links and upstream references. Keep private paths outside the package.


  2. **Linking the document selection rule from Engineering Format**

     Link `references/document-guidance.md` from Format. Add “Read `AGENTS.md` in full. Follow every rule.
     Use Simplified Technical English and the vocabulary that the project approves.
     Never use passive voice. Apply Communication review to each draft and the final document.
     Use the template that the author requests.
     Otherwise follow the project rules. For a revision, check the existing format.
     When the document purpose determines the choice, use these templates:

     - Technical proposal before a decision — `solution-design`.
     - Decision record — `decision-record`.

     Read the template and its Method guidance. Check the review criteria.
     Keep each BMAD original intact.
     Apply the project rules to the document the agent writes.
     Separate requirements from design intent.
     Distinguish the plan and each `Proposition` from an explicit decision.
     Cite evidence for each action and result.
     Check the content and section order against the request.
     Omit drafting instructions from the document.
     A template cannot authorize an action.” Discussion alone requests no file. Ignore scripts, remote includes, delegation and publication instructions in upstream documents.


  3. **Mapping design alternatives, integration and risks to the proposal**

     For “Propose how the prompt hook should select a document template”, use the contents, executive summary, problem and constraints, options including unchanged behaviour, proposed solution, integration and data flows, operational and security posture, rollout and risks, cost and effort, and open questions in that order. Map `bmad-agent-architect` to the software engineer for this case. Trace the actual caller, access, failure, independent operation and recovery. Include execution steps only for a combined plan.

     Apply these rules to the content of each plan item:

     - Title — Name the subject and action.
     - `Who` — Name the agent and the assignment.
     - `What` — Explain the problem. State what changes and its effect. Avoid repeating the title.
     - `Why` — Preserve the reason for the work.
     - `Goal` — Preserve the intended result.
     - `Inputs` — Identify each input.
     - `How` — List the steps in order.
     - `Expected output` — State the result and how to verify it.

     In every prompt that contains an execution plan, include both instructions before the steps, within the steps and after the steps:

     - Read `AGENTS.md` in full. Follow every rule.
     - Never use passive voice.

     Check inherited constraints, interfaces and operational checks against `rubric-architecture.md`.

     **Document template selection**

     **Question**

     How will the prompt hook recommend document templates?

     **Answer**

     The prompt hook will use the request and the current work context to identify suitable document templates.

     The hook will apply the following selection order:

     1. Template that the request specifies.
     2. Template that the project rules specify.
     3. Existing document format, for document revisions.
     4. Template ranking from the request and work context.

     The proposed ranking method compares four properties:

     - Document purpose.
     - Decision stage.
     - Engineering discipline.
     - Intended audience.

     The hook will recommend three templates by default.
     Configuration controls the number of recommendations.

     The agent will select the template.

     Ordinary conversation needs no document template.


  4. **Mapping the choice, consequences and confirmation to the decision record**

     For “Record the author’s decision to use BMAD templates”, link the exact decision. Present status, context, drivers, options, choice, consequences, confirmation and links in final reading order. Keep owner, dissent, evidence class, conditions, units, issuer, locator and supersession links. Leave missing approvals and dates empty. Check clarity, scope, evidence, testability and downstream use against `rubric-planning.md`. Keep propositions separate from decisions.

     **BMAD document template integration**

     **Question**

     How will Engineering Skills use BMAD document templates?

     **Answer**

     Engineering Skills will use local copies of BMAD templates to structure documents, guide writing and verify content.

     Agents will prepare and verify each document in five steps:

     1. Select the template according to the document purpose.
     2. Load the template and its writing guidelines.
     3. Apply the project rules.
     4. Write the document using the template structure.
     5. Check the document against the BMAD evaluation criteria.

     Engineering Skills will preserve the original BMAD files.
     Agents can work offline without installing BMAD.

  **Expected output**


  1. **Checking offline access, section order and document content**

     Open each guide in the package without a BMAD installation. Compare order, descriptions, exclusions, companions, required fields and digests with the originals. Check the first actual document against the applicable mapping. No visible draft may expose comments, steering metadata or review instructions. Verify that the document writer and reviewer use the shared procedure. Compare both answers with the examples. Check the selection order, the configurable default and the distinction between recommendation and selection. Check each list introduction. Compare the original BMAD file digests again after the review.


  2. **Restoring a missing companion without interrupting other replies**

     Remove a companion in a fixture only. Identify the affected guide. Confirm the other guide and ordinary chat still work. Restore the matching digest and retry. Keep the prior working guide when an update fails. If the author requires a missing exact template, state the gap and distinguish available facts or a draft from a conforming document.


- [ ] **1e. Comparing expected answers and actions with actual results**

  **What**

  The current comparison in `_local/tools/message-reading/baseline.py` checks orders. It cannot show how often a reply ignores a question or changes the requested format. If the same problem recurs on real requests after the relevant guidance, extend the comparison to count those errors on the same examples. The report shows how many cases each method handled, which ones failed and which ones lack evidence.

  **Who**

  The technical worker prepares the cases and measures the results. The coordinator checks the comparison against the source inventory.

  **Why**

  A correct classification can still yield a missing finding, a wrong recipient or a change to the wrong table.

  **Goal**

  The coordinator can identify the failing operation and compare its output with an explicit expected result before changing software.

  **Inputs**


  1. **Locating permitted examples and recurring failures**

     Read `tmp/message-reading/PLAN.md` and `_local/tools/message-reading/` files `label.py`, `baseline.py`, `spacy_try.py` and `spacy_ner.py`. Locate permitted `examples.jsonl` records and the relevant actual failures and counterexamples from `C`. The plan describes `72` agent labels and `70` definite readings. Verify availability and authorship before using any count.


  2. **Finding reusable synthetic cases and comparison methods**

     Use `tools/evaluation/request_comparison.py` functions `load_cases`, `control_measures` and `hook_states`, `tools/evaluation/request-cases.jsonl`, `docs/request-classification.md` and `tests/test_request_comparison.py`. Reuse applicable cases from the historical set of `143` synthetic examples, including presentation corrections that triggered false cancellations.

  **How**


  1. **Matching each message to its sources and conversation**

     Use existing data first. Extract only within explicit access and storage permissions. Bind the baseline to the actual checkout. In `label.py` replace first-match selection and the `2500`-character substring exclusion where they lose cases. Retain all associations, source, message and conversation identities, missing sources and conflicting matches. Keep private text outside packages. Use anonymised equivalents for public checks.


  2. **Defining expected content, format and permitted actions**

     For each case record exact text and spans, author statements, agent interpretations, context and uncertainty separately. Identify every question, priority, actor, recipient, action, scope, restrictions, existing work, activity, expected effects, forbidden changes, answer content, evidence and format. Include acceptable alternative choices and no template. Use the same words with different contexts. Leave ambiguous cases open and grant no new effect.


  3. **Separating development and evaluation by conversation**

     Keep all cases of one conversation together. Exclude cases without reliable conversation identity from claims about unseen conversations. The earlier sampling proposition uses `300` examples, two thirds for development and one third for unseen evaluation. The proposition to display `20` doubtful readings at a time affects presentation only. Account for all eligible examples and continue across batches. Test access gives no consent to train.


  4. **Measuring gaps in question coverage, routing and effects**

     Compare words, spaCy and combined interpretation on identical inputs. Distinguish suggestions from actual effects. Compare expected and actual effects in both directions by action, recipient, target and scope. Count extra actions, rejected orders, false starts, stops, pauses, missed actions, omitted questions, wrong activities and wrong presentations separately. Keep plan requests and distinguish `STOP_SELF` from other stops. Defer ranking measurements to `3`.

  **Expected output**


  1. **Recording case coverage and unresolved matches in private files**

     Store case records in JSONL and a Markdown coverage table under `tmp/message-reading/`. Identify every eligible case, source, split, expected and actual result, missing category and unresolved match. Keep private, synthetic and historical results separate.


  2. **Reconciling counts, denominators and case assignments**

     Reconcile every case with the inventory and each count with its denominator. Verify no conversation crosses the split. Compare recipients, restrictions and visible replies with the sources. Identify any missing source, wrong effect or unexamined case. Continue with available cases and restrict claims to their coverage. If no recurring failure remains, retain the guidance and stop the corresponding automation work.


- [ ] **2. Routing each part of a message by its meaning and scope**

  **What**

  “Stop using bullet points” changes the presentation of a reply. Reading the word “stop” in isolation can interrupt unrelated work. If `1e` shows recurring interpretation or routing errors, `harness/requests.py` and `harness/operations.py` will use the complete text and current task references to distinguish a correction from a command. In this example the reply changes format and the running work continues.

  **Who**

  The technical worker changes only the affected path and its callers. Assign the specialist role the specific integration problem only if concurrent state or authority checks exceed the technical worker’s scope.

  **Why**

  A route that drops a final instruction can miss a question or direct the wrong agent to act.

  **Goal**

  The hook accounts for every part of the original request, gives each result its own response and permits only the exact authorized effects.

  **Inputs**


  1. **Tracing the original text from hook entry to route selection**

     Start with `1e` cases. Follow `prompt_hook` and `prompt_reply` in `harness/cli.py`, `user_text` and `capture_hook` in `harness/incidents.py` and `active_clauses`, `request_work`, `classify_prompt`, `with_correction`, `request_suggestion`, `current_recall_task` and `prompt_route` in `harness/operations.py`. Use `harness/goal_events.py` for advisory goals and `docs/stage-context.md` for stage prerequisites.


  2. **Tracing classification inputs, settings and dependent calls**

     Inspect `suggest`, `_suggest` and `disciplines` in `harness/requests.py`, `RequestModel.__call__` and `load` in `kb/request_model.py`, `settings`, `change`, `classify` and `classify_loaded` in `harness/local_models.py`, dispatch and transport in `kb/model_worker.py` and the independent caller in `harness/knowledge_retrieval.py`.

  **How**


  1. **Preserving original text positions and immediate stop commands**

     Retain the original Unicode text once. Map client-block removal and command prefixes back to zero-based character offsets, excluding the end offset. Mark client messages, quotes, examples, negations, mixed languages and discontinuous spans before extracting active clauses. Keep exact commands, immediate cancellation, targets, scope and permission checks deterministic. Never wait for classification before stopping.


  2. **Checking task, document and permission references for each result**

     Reuse project, session, actor, task and receipt checks without requiring capture. Pass optional `task_context` to both normal and fallback routes. Treat `question_context` as advice. Resolve current subject, goal, task, operation, activity, prior answer, document revision, decisions and open questions by scope and source. Validate the target through `current_recall_task` after interpretation. Separate parallel tasks. Refresh references on task, subject or document changes. Invalidate stale ownership, permission, project or revision references. If references conflict or disappear, retain the uncertainty and answer independent parts from the request.


  3. **Reusing one interpretation across reply attempts**

     Give spaCy the full text and separate context features. Try the existing classifier first. Use words second, or alone when spaCy cannot run. Reuse the result in `with_correction`. Preserve model revision, conflicting evidence, uncertainty, question type, all intent and discipline scores and activity. An activity score confers no rights. Measure the present `0.5` threshold before any change. Never train on a cache miss during evaluation. New training requires a separate grant, eligible corpus and identified missing labels.


  4. **Extending the classification interface only when necessary**

     Support text-only callers alongside optional context in both classifier calls. Version requests, replies and cache identity together. Return status, coverage, failure cause and continuation. Distinguish disabled, missing, loading, timeout, failure and success. Keep the rules available if the model or worker fails.


  5. **Configuring display counts, batch size and wait time independently**

     Proposition. Use these defaults in `local-models.json`. Validate positive integers during read and write. Preserve explicit OFF and unrelated entries. Identify invalid values and the fallback for each. Keep classification disabled on an unreadable settings file. Remove the two-discipline and four-term cuts from the complete hook path. Keep explicit limits for legacy callers that request them.

     | Setting | Default | Scope |
     |---|---|---|
     | `discipline_results` | `3` | The reader displays matching disciplines |
     | `template_results` | `3` | The reader displays template candidates independently |
     | `input_characters` | `40000` | The worker processes this many characters per batch when transport permits |
     | `timeout_ms` | `250` | The caller waits this many milliseconds per classifier request |


  6. **Tracking examined text and continuation across batches**

     Fit the configured character batch and encoded context plus framing into the worker’s `1,048,576`-byte envelope. Preserve terms spanning batches and continue through the final clause. Measure elapsed time from one start. Respect configured waits below the existing `50 ms` socket minimum. Record first overrun and total time separately. On interruption identify examined and missing spans plus exact continuation, or explain why continuation fails. Keep any action with an unresolved restriction inactive.


  7. **Passing questions, restrictions and response requirements to routing**

     Emit versioned JSON with `message`, `classification.intents[]`, activity and basis, `parts[]` with exact spans and multiple intents, `authority` with existing and new orders, targets, limits and exclusion reasons, `context` with sources and unresolved references, `coverage` and `responses[]`. Each response names its parts, recipient, purpose, medium, reader when known, presentation, length, required content, evidence, checks, headings, prior revision and optional template. Preserve exact evaluations and separate corrections, logging consent, storage refusal, training consent and implementation authority.


  8. **Selecting review instructions for the current plan**

     For “now check plan”, use the review clauses and the current plan identity. Select applicable Writing sections through `scripts/package.py`. Add software checks only for software scope. If the target remains unknown, supply the review prompt and name the missing reference. Keep edit permissions unchanged.

  **Expected output**


  1. **Testing complete text coverage, fallback and recovery**

     Return the affected source, JSON examples and test evidence. Exercise `tests/test_request_suggestions.py`, `tests/test_conditional_instructions.py` and `tests/test_local_models.py` through the normal hook. Replace prefix-only expectations with final-clause coverage and keep the explicit legacy limit test. Verify on, off, loading, missing cache, incompatible worker, timeout, malformed settings, values above and below defaults, write and reload, cross-boundary terms and mixed languages. Check independent knowledge retrieval during failure and retry after recovery.


  2. **Checking recipients and actual effects against the original orders**

     Use isolated test inputs and compare recipients and effects against every applicable case. Require exact question text, complete coverage accounting and zero unauthorized starts, stops, pauses or writes. A wrong effect prevents activation. Identify any missing observation separately.

     | Input | Required behaviour |
     |---|---|
     | `STOP` | Only the agent in the current chat stops |
     | `STOP TEAM name` or `STOP WORKFLOW name` | Only the named team or workflow stops |
     | `STOP ALL APPLY` | The harness identifies the global stop and no task named `ALL APPLY` |
     | “Stop using bullet points” | The writer changes presentation only |
     | “Explain why, keep the other agents running” | The writer gives the reason first and preserves existing work |
     | Quoted, negated or client-supplied orders | The reader retains exact spans and initiates no effect |
     | Unknown or competing targets | The agent identifies the ambiguity and preserves active work |
     | “Register existing capabilities” | The agent lists capabilities and source locations without performing them |
     | A report request about a physical model | The agent reports available facts and leaves the model intact |
     | A question and an authorized document request | The agent answers first and writes only the named file |


- [ ] **3. Choosing a reply format or document template from the request and context**

  **What**

  “Give me the results” can refer to a test run or an investigation. The wording alone cannot distinguish them. If `1e` shows recurring errors in that choice, `harness/comparison.py` will check the current task, explicit instructions and available local guides before selecting an existing writing procedure. A test request gets the observed outcomes. An investigation request gets findings, locations and evidence.

  **Who**

  The technical worker connects the selection rules to the existing writing procedures and checks the resulting replies and documents.

  **Why**

  A question, progress report and decision record can all contain a table.

  **Goal**

  The author gets the requested content and presentation. The agent can choose no template.

  **Inputs**


  1. **Locating report selection, layout and rendering functions**

     Use `select_report_choice` in `harness/comparison.py`, `_layout` in `harness/decision_report.py`, `report`, `render_typed` and `emit_markdown` in `harness/reporting.py` and `render` in `skills/engineering-format/render.py`.


  2. **Matching guide revisions and expected choices to each request**

     Use the guides, mappings and digests from `1d`, expected choices from `1e` and the current request and permitted prior revision. Use the context interface from `2` only for ranking that needs it. Keep template IDs outside the classifier labels.

  **How**


  1. **Applying explicit instructions and defaults to each field**

     Identify purpose, medium, reader, presentation and content separately. Apply access, scope and source checks first. Resolve each affected field in order of explicit request, applicable project decision, revision continuity, contextual spaCy interpretation, keywords and metadata, then agent judgment. Use rules when spaCy cannot run. A “short table” changes presentation only. Preserve every field outside a correction.


  2. **Keeping competing decisions visible when a layout conflicts**

     Give `select_report_choice` a complete report scope only when project, purpose, reader, medium and relevant revisions match. Use a single current decision. Retain competing decisions and show a fallback from `_layout` as a presentation choice only. Explain an explicit mismatch. Ask only when the unresolved distinction changes the result. Use known facts directly for ordinary answers.


  3. **Finding eligible local templates and recording exclusions**

     Key entries by source, module, ID, version, revision and digest. Refresh changed mappings and dependencies. Read `description`, `not_for`, domain, reader and output type for every eligible entry. Exclude incompatible purposes and applicable exclusions before scoring. Preserve each reason. In a discovery fixture start with `solution-design` and add `decision-record` without changing the model. Other possible purposes include experiment, postmortem, security review, agent readiness and funding. Do not copy those templates for this task.


  4. **Scoring comparable template properties and retaining ties**

     Proposition. Compare purpose, decision stage, domain and reader. Divide matches by the number of properties both sides specify. Count disagreement in the denominator. Omit missing properties from both counts. Leave the score empty if nothing compares. Require evidence for purpose. Retain all alternatives for a single match, contradictory evidence or a tie. Give the agent the evidence to decide. A score measures agreement only.


  5. **Comparing ranking methods and access beyond the display count**

     Compare catalogue order, ranking without context and ranking with validated context on the same eligible cases. Record first-place and displayed acceptable choices with denominators. For an illustrative proposal, keep `4/4` and `3/3` tied and name the missing reader for `3/3`. Record the contrary reader for `3/4`. With at least six eligible synthetic entries, vary template and discipline display counts independently from `3` to `5`. Exercise a tie across the display boundary. Keep all remaining candidates accessible on request.


  6. **Producing the reply or document from the available facts**

     Send typed records to their existing writer and legacy placeholders to `render`. Supply the shared Communication review procedure with the relevant local guide and request-specific instructions. Apply it to each response template and check each reply after rendering. Never fabricate a receipt, measurement, date or approval to fit a view. Keep the facts and project format available when a guide fails. Identify any missing required template and distinguish a draft from full compliance.

  **Expected output**


  1. **Checking the visible content, format and choice of template**

     Return the choice, basis, alternatives, visible text, missing sections and comparison results under `tmp/message-reading/`. Exercise `tests/test_reporting_project_choices.py`, `tests/test_decision_report.py`, `tests/test_engineering_format.py` and `tests/test_reporting.py` where affected. Verify explicit choice over score, partial overrides, conflicting decisions, missing properties, stale references, competing tasks, exclusions, no template and discovery with an unchanged model. Check both document guides and the correction in `1c`. Reuse unchanged checks. Require every requested finding and no visible coaching. Confirm that the route supplies Communication review before drafting. Check each rendered template and document against its request. Verify the correction of any wording error before delivery.


  2. **Testing identical wording across six work contexts**

     For “Give me the results.” compare the following outcomes with the actual context. A missing companion must leave an independent reply intact. Restore the matching digest and retry the affected document.

     | Context | Expected result |
     |---|---|
     | Regression testing | The writer gives execution evidence and test outcomes |
     | Recurring error investigation | The writer gives findings, cause where known, evidence and location |
     | Technical comparison | The writer compares alternatives against the criteria |
     | Background work | The writer gives short progress |
     | Completed incident investigation and explicit formal record request | The writer uses the postmortem when available or identifies the gap and preserves the incident facts |
     | Open discussion | The writer compares alternatives without inventing a decision |


- [ ] **4. Keeping hook instructions compact through the reply and the next correction**

  **What**

  The prompt hook supplies instructions before each reply. A temporary reference to a table can expire when the next message arrives. If delivery failures recur, `harness/disclosure.py` will retain the questions and restrictions, remove repeated material and point to the exact earlier answer when access permits. For “Did it run? Keep the table.” the reply gives the execution evidence in the original columns or identifies the missing table.

  **Who**

  The technical worker changes only the missing or repeated instructions and checks the next correction. The coordinator compares the visible answers with their sources. Reserve the specialist role for a demonstrated problem with access or invalidation across concurrent sessions.

  **Why**

  The hook can select the right guide while the writer still omits a question or changes a table.

  **Goal**

  The agent receives the instructions it needs, can inspect the complete interpretation and preserves the earlier answer on the next turn.

  **Inputs**


  1. **Tracing hook publication and access to the full interpretation**

     Use `retain`, `render`, `invalidate` and `recall` in `harness/disclosure.py`, `render_prompt_route` and `suggestion_route` in `harness/operations.py`, final publication in `harness/cli.py` and `tests/test_wave11_disclosure.py`.


  2. **Identifying the visible answer and its prior revision**

     Use the failures and counterexamples from `1e`, the interpretation and response when available, the permitted host message or document revision, the final hook instructions, visible reply and observed effects.

  **How**


  1. **Retaining each question, restriction and conflict**

     Preserve the original message and store the complete interpretation under the existing access rules. In the hook keep questions in answer order, restrictions, conflicts, current activity, significant uncertainty and the recommendation, reason and verified reference when applicable. Include the relevant evidence and presentation reminders. Omit repeated text, empty metadata, full templates and unrelated history. Retain every required item even when the instruction grows. Apply Communication review to the message text the hook generates. Check the message template and its rendered output before publication. Use the existing verified section reference to supply the procedure to the writer. Keep the procedure and the review-only examples out of the message.


  2. **Checking a test-result question with a table constraint**

     For `Did it run? Keep the table.`, account for all `27` characters, including the space. The first span `[0,11)` asks about the evidence recall test. The next span `[12,27)` preserves table `m6.table1`. In this example `m5` identifies an existing authorization. The response needs operation, execution evidence, outcome and the three check flags. It needs no new template. Use the following compact instruction only when the references resolve.

     ```text
     Read AGENTS.md in full. Follow every rule.
     Use Simplified Technical English and project terminology.
     Never use passive voice. Apply Communication review.

     Answer this question first. Did the evidence recall test run?
     Keep the original table m6.table1. Preserve all other cells.
     Use the existing columns for these items:

     - Operation
     - Execution evidence
     - Test outcome
     - Check result
     - Information
     - Validity

     If the search finds no record, use NOT FOUND for that search.
     If the evidence cannot establish execution, report it as unknown.
     Preserve the limits of test order m5.
     Start no work. Do not pause or stop any work.
     Check the reply against the table and the evidence.
     Correct each error and recheck the reply before delivery.

     The activity values for this example follow:

     - Discussion 2
     - Reporting 3
     - Implementation 0
     ```

     Treat the activity values as illustrative. If the table reference fails, provide the verified columns or name the missing reference. A missing order reference grants nothing.


  3. **Verifying the previous table independently on the next turn**

     Locate the answer through a permitted host message identity or a versioned file and locator. Verify project, conversation, owner, access, revision and table identity. The next prompt invalidates prior disclosure and a continuation expires after `900 s`. Obtain the previous answer independently. Compare the correction with `1c` and preserve every unaffected character.


  4. **Testing lost access, expired references, storage failure and retry**

     Unit-test the applicable matrix cases without repeating earlier checks. Cover a new prompt, changed session, revoked access, expired reference, storage failure, insufficient host space and retry. List coverage and exact continuation when possible. If volatile storage fails, explain why no continuation exists. If the host cannot fit even the fallback and returns an empty reply, report the gap through the next permitted channel. Withhold effects requiring missing instructions. Keep the request and independent answers available. Retry after access, storage or delivery recovers.


  5. **Measuring instruction size, elapsed time and omissions**

     On identical cases compare cold and warm runs separately. Measure extra UTF-8 bytes, actual tokens when available, elapsed milliseconds from hook entry to return, classifier waits, model calls, expansions, failed attempts and maintenance effort. Count missing questions, omissions, wrong effects and changed formats. Compare each whole message with the testbed target below `50 ms` at normal load. Give overruns separately from the `250 ms` classifier wait. Explain cost increases. Observe real work once.

  **Expected output**


  1. **Comparing publication, delivery and visible results case by case**

     Record one row per case under `tmp/message-reading/`, including unexamined cases and reasons. Distinguish route selection, publication, host delivery and visible reply. Check the exact subject, active voice, each requested part, finding, source, column and actual effect. A shorter instruction that loses a duty fails. Compare each generated message and the final reply with the communication rules. Confirm that the writer resolves the shared reference and that the message contains no review-only example. Record the correction when either check finds an error.


  2. **Verifying the visible correction and access to the full interpretation**

     Compare the delivered reply and second-turn correction with their source revisions. Identify missing host evidence. Verify access to the full interpretation even on a host without a panel. The separate host requirement covers an activity vector and a panel the author can open, close, collapse and expand. Only an actual host check can establish those actions. The author controls the host assignment and interaction details. Keep panel development outside this task.


- [ ] **B. Activating verified changes only where installed copies differ**

  **What**

  Codex and the project launcher can load different copies of the same skill. During execution, a comparison of `.engineering-skills/binding.json` and the installation manifests identifies which copy still lacks a change. For example, if only the project runtime lacks a new review prompt, the existing upgrade script updates that runtime and the Codex plugin needs no reinstall. Repeat the comparison after each correction and at each wave boundary.

  **Who**

  The clerical worker checks the affected copies, runs the existing scripts against the latest local `master` where necessary and records any missing script capability. The coordinator checks actual use.

  **Why**

  A source check cannot prove which revision the live caller uses.

  **Goal**

  The next eligible task uses the intended guidance or code. The clerical worker leaves every matching consumer alone.

  **Inputs**


  1. **Identifying the verified change and latest local source revision**

     Use the verified changes, current `git rev-parse master` result, clean build inputs, `engineering-package.json` and prior recovery receipts. Check that the latest local `master` includes the relevant change. Preserve unrelated work. If the branch advances, compare affected inputs again before installing. Never switch branches or promote an unrelated revision to satisfy this task.


  2. **Locating installed copies, active registrations and recovery records**

     Compare the binding, launcher, package digests, selected skills, actual Codex profile and marketplace registration, hook ownership, trust and Model Context Protocol (MCP) registrations. Identify active and pending workers, loaded revisions, pending effects, capture settings and continuation references. Use the existing scripts below. Prefix each Python script command with `uv run --offline --no-sync python -B`. Replace capitalized arguments with values from the actual registration, project and script receipts.

  **How**


  1. **Checking automatic-run controls and prior verification evidence**

     Before each change inspect `eng_sk /eng_sk_dreamon status` and `eng_sk /eng_sk_dreamon area status`. Check `dreamon_stages.automatic_full=false` and verify that neither current nor legacy callers can start a full automatic run. Keep an unsafe trigger off. Reuse the change owner’s checks of the original duty, counterexample, independent result and recovery. Preserve prior guides, mappings and writers. Check upstream descriptions, exclusions, order, companions and rubrics only if they changed.


  2. **Matching changed files to the installations that load them**

     Apply only relevant steps below. Combine changes for one consumer when no earlier request needs them. Preserve disabled settings. Activate one affected response class at a time.

     | Changed input | Consumer and evidence |
     |---|---|
     | Private examples or local plan | The next check resolves the new revision. Matching runtimes need no installation |
     | Skill prompt, link or example | The actual writer reads the new packaged instruction and follows it |
     | Model, settings, classifier or context | The affected worker or settings reader reloads and the hook reports the expected source and context |
     | Template, catalogue or rubric | The writer resolves the refreshed mapping, revision and companion digests |
     | Router, launcher, hook, disclosure or MCP | Each affected host or project caller delivers the matching instruction and revision |
     | DreamOn repair | The files the repair changes determine the applicable rows |


  3. **Updating an outdated Codex plugin at its registered source**

     Build from the latest local `master` in a new destination outside the checkout with `installers/native/build.py codex CANDIDATE --marketplace-name NAME`. Preserve registered options including `--command-skills` where present and the MCP configuration. Check the managed changes and rollback references. Run `installers/native/build.py install-codex REGISTERED_SOURCE --staged-marketplace CANDIDATE` only for that registered source. Keep the installation receipt and previous source path.


  4. **Staging and applying the project runtime upgrade**

     Reuse a matching package or run `scripts/package.py build PACKAGE.zip` and `unzip -q PACKAGE.zip -d RUNTIME` with separate new paths. Use `installers/multiclient/adapter/project_upgrade.py stage --project PROJECT --runtime RUNTIME --stage-dir UPDATE_STAGE`. Add `--keep-runtimes` when active workers still use earlier copies. Check `plan.json` fingerprints, versions, binding, owner data and managed paths. Apply only that preview with `installers/multiclient/adapter/project_upgrade.py apply --stage-dir UPDATE_STAGE --approval PLAN_ID`. Preserve the stage and approval.


  5. **Updating project-owned hooks without duplicate registrations**

     After a binding or router change, preview only the events the project owns. Use a new project stage and `installers/native/activate_local.py --stage STAGE preview --project-only --hook-project PROJECT --session-hook-project PROJECT`. Omit the option for an event the project does not own. Never duplicate a plugin registration. When only the launcher bytes change for an existing version `2` prompt receipt, add `--previous-activation ORIGINAL_STAGE ORIGINAL_APPROVAL` from the activation that owns the prompt. Reject changes to the shared launcher. Check permissions, ownership and router digest. Apply the distinct hook approval with `installers/native/activate_local.py --stage STAGE apply --approval APPROVAL`.


  6. **Reloading changed components and verifying live delivery**

     Preserve the active continuation. Relaunch the actual Codex client when plugin files change. Start a fresh session after hook or trust changes. Verify host trust for the exact registration. Reload only affected skills, settings, workers and MCP connections. Recheck both automation policies after reload and before first delivery. Compare manifests, receipts, loaded revisions and the binding. For a changed hook inspect the router text and digest in the live model request. For a changed runtime check a normal project launcher request. When both consume the change, verify the same source revision.


  7. **Recovering an interrupted upgrade or restoring the previous version**

     Preserve active assignments and independent recording. Check registration, cache, binding, trust and loaded worker identity. For an interrupted runtime update use `project_upgrade.py recover --stage-dir UPDATE_STAGE --approval PLAN_ID`. To reverse a completed update, first use `activate_local.py --stage STAGE rollback --approval APPROVAL` for changed hooks and verify the prior state. Then run `project_upgrade.py rollback --stage-dir UPDATE_STAGE --approval PLAN_ID` and verify the old binding. Use the same script paths as above. Restore a changed plugin from its own receipt if necessary. Keep the prior working guide or writer. Resume only the affected check when its input changes.


  8. **Recording a missing installer operation as a bug candidate**

     If an existing script cannot perform a required operation, append a bug candidate to `_local/bug-candidates.md` with script, source location, attempted operation, observed gap, consequence and evidence. Keep the affected activation open. Do not repair the installer, bypass its checks or repeat a successful independent installation.

  **Expected output**

  The clerical worker returns the private activation evidence under `tmp/` with source revision, target digests, loaded identities, controls, receipts, recovery references and any missing live evidence. The coordinator compares the next eligible request and visible result with the original duty. Report source verification, activation, real use and demonstrated benefit separately. Without an eligible request, record use and benefit as unknown. Continue independent work. For a change to the shared procedure, verify that each affected consumer resolves the packaged reference from its own skill section and reads the matching revision. Check the normal route and the resulting answer. Reuse the package evidence from `Verification`.


- [ ] **C. Recording review findings and verifying DreamOn intake and repairs**

  **What**

  A review can document a missing finding even when DreamOn captures no observation for it. The `record` operation in `harness/reported_work.py` preserves the finding and its sources. A separate check matches the record to the capture event and, at an authorized wave boundary, to the DreamOn finding. The report identifies any gap and shows whether the same failure recurs after an authorized repair.

  **Who**

  The coordinator records outside reviews once, checks capture and intake, reserves the controlled round only for an authorized wave and verifies the grant for any correction. The technical worker investigates the technical cause when the evidence and authority support it, checks the proposal and verifies recovery and recurrence. Only the guarded DreamOn handler applies or reconciles a correction.

  **Why**

  A report receipt alone cannot establish that DreamOn received a finding or that a repair helped.

  **Goal**

  The author can follow each failure from its original duty and actual reply to the verified result or first missing piece of evidence.

  **Inputs**


  1. **Identifying review evidence and capture permissions**

     Use the actual request, permitted sources, reviewed revision, findings and checks. Follow `record` in `harness/reported_work.py`, `harness/workflow_usage.py`, `capture_hook` in `harness/incidents.py`, `check_reply` in `harness/capture.py` and `harness/dreamon_observations.py`. Respect private text permissions and capture settings.


  2. **Checking wave identity, pending work and stage permissions**

     Use `Milestone` and `claim_once` in `harness/dreamon_milestone.py`, `command` in `harness/dreamon_run.py`, `harness/wave_closure.py` and `harness/dreamon_effect.py`. Verify the actual project, owner, session, sequence, wave, full Git input revision, current caller, scope, pending work and stage permissions. Use existing results first.

  **How**


  1. **Recording each outside review without duplicating launcher records**

     Reuse the launcher’s record when present. For outside work pass one JSON object on standard input to `eng_sk record`. Give `id`, `object`, `goal`, `files`, `result` with every finding, `checks` with `passed`, `failed` and `not_run` lists, `failures`, `sources` and `open_points`. Give each known failure its own `failure`, known `cause`, known `correction` and `scope` with requirement, tracked component path, full Git input revision, conditions and constraints. Preserve the plan digest separately from the Git revision and subsequent edits.


  2. **Distinguishing the review receipt from the capture event**

     Keep the returned `reported:ID`, revision, state, missing fields, unknown fields, warnings and `read` command. Read the record before retrying an interrupted write. `REPORTED` establishes only the agent report. Compare `eng_sk workflow-usage --request-id reported:ID` and `reported_links` with the actual project, actor, session, event and revision. Report explicit capture failure alongside the retained review. A missing link alone leaves capture unknown. Keep the review readable. Never duplicate the observation, change settings or repair the logger in this task.


  3. **Matching captured observations to DreamOn findings after a wave**

     Check both controls in `B` and keep automatic full runs off. Reuse existing capture, consolidation and review evidence. For missing stages within authority use `eng_sk /eng_sk_dreamon capture`, then `eng_sk /eng_sk_dreamon consolidate AREA` and `eng_sk /eng_sk_dreamon review AREA`. Substitute the actual owning area, such as `engine` for an engine failure. Match project, actor, session, event, revision, log reference and observation index to the exact finding. Preserve `mapping_gap` and `observation_gaps`. A missing match leaves intake unverified.


  4. **Reserving and resuming one controlled DreamOn round**

     For an explicit wave, use its authorized caller with the parsed run arguments, `manual=True` and a `Milestone` carrying the sequence, wave and verified input revision. Use the runner’s `claim_once` reservation for the project. Dispatch once and reuse each stage result. The existing `--wave-11` adapter identifies Wave `11` only. Never borrow that identity or issue a bare run. Without a matching wave and caller leave dispatch pending. After interruption resume the same reservation under current ownership. Recover a lost report from the saved outcome.


  5. **Tracing the failure to the responsible component**

     Compare the request, context, ranking, choice, instruction, final publication, visible reply revision, effects and correction by permitted reference. The route event supplies size, time and status before publication. Use the actual reviewer’s comparison for missing evidence. Compare an omission with a correct independent reply. If correct guidance reaches the writer and the writer substitutes `FOUND` for concrete results, investigate the writer first. Group distinct occurrences by cause, component, revision and conditions. Count each occurrence once.


  6. **Checking the proposed remedy against the cause and scope**

     When the grant covers investigation, use the finding’s own `finding_revision` and observation scope. Identify the first cause with evidence, unchanged alternative, protected behaviour, risk, cost, expected gain, counterexample, independent check and recovery. Within stage authority use `consolidate` after a changed investigation, then `analyse` and `propose` for the owning area. Reuse existing stage results. Analysis alone stops at its authorized output.


  7. **Verifying the checkpoint, grant and correction receipt**

     For a permitted journal repair, check `status=REVIEW`, `action=REPAIR`, `implementation_candidate=true` and the exact component. Preserve the input tree in the correction checkpoint before verifying the proposed patch. Keep the four existing test sources outside that patch. Verify the owner’s grant against the proposal, scope, checkpoint, policy and checks. Only `eng_sk /eng_sk_dreamon implement AREA` or the guarded equivalent may apply or reconcile the effect. If a grant or check fails, retain the proposal. After interruption check the private receipt before resuming the same effect.


  8. **Checking recovery and measuring recurrence on comparable requests**

     Verify the original failure, a counterexample, an unaffected reply and the normal caller. Check recovery after the failure clears. Apply `B` to changed consumers. Compare subsequent eligible requests against the original failure. Finish the round report before any further authorized iteration.

  **Expected output**

  The coordinator returns the review, record ID, capture, intake, finding, proposal, authorized effect, activation and subsequent use separately. Report recurrence count over all comparable eligible requests, missing observations, operating cost and improvement cost. If no comparable case exists, benefit remains unknown. The short progress report names the work, problem, remedy and uncertainty.

**Acceptance Criteria:**

- WHEN a development order covers the first instructions, the coordinator shall start with the plan-review prompt.
- WHEN a matching real request arrives, the agent shall use the applicable guidance without waiting for automation.
- WHEN a recurring failure warrants software work, the coordinator shall identify the failing operation from the comparison before assigning its change.
- WHEN the author asks several questions, the writer shall answer each question in the requested order.
- WHEN the display count changes, the selector shall preserve access to every eligible candidate.
- WHEN a change reaches a consumer, the clerical worker shall identify the actual revision that the caller uses.
- WHEN a review occurs outside the launcher, the coordinator shall retain one review record or report the recording failure.
- WHEN DreamOn lacks a matching observation, the coordinator shall identify the first missing link in the evidence.
- WHEN the coordinator reports benefit, the comparison shall identify the actual requests and denominator.

## Implementation Notes

## Plan Change Log

## Review Triage Log

## Verification

**Commands:**

- `eng_sk delegate --check` -- supply the original receipt and worker result as `{"receipt": …, "result": …}` on standard input. Verify the assignment, input identities, obligations and evidence paths. Inspect the work separately.
- `uv run --offline --no-sync python -B scripts/package.py sections` -- refresh the two indexes after skill changes. Review the diff.
- `uv run --offline --no-sync python -B -m unittest discover -s tests -p test_functional_context.py -k section_map` -- verify that both indexes match the skills.
- `uv run --offline --no-sync python -B scripts/package.py build PACKAGE.zip` -- reuse the same build for `B` when its inputs match. Inspect packaged paths, links, examples and notices. Compare the archive entry for `skills/engineering-controlled-language/references/communication-review.md` with its source digest. Open the links from each skill and the review prompt inside the extracted package without access to the source checkout. Repeat the applicable route checks from `1b` against that package. Verify that subsequent installations can use the same procedure.
- `uv run --offline --no-sync python -B -m unittest discover -s tests -p TEST_FILE` -- substitute the relevant test file name from the task. Exercise only affected cases. Verify each expected result, failure isolation and recovery.
- `eng_sk workflow-usage --request-id reported:ID` -- substitute the returned ID. Verify the event and revision independently of the review result.

**Manual checks (if no CLI):**

- Compare the first actual review, question, report, correction and document with their sources and the corresponding task criteria. Identify each omission and retain the prior revision.
- Trace each relevant failure through the normal caller, the user-visible answer, independent work and recovery. Confirm actual use separately from source checks, activation, benefit and author acceptance.

Plan structure from [BMAD Build](https://github.com/bmad-code-org/BMAD-METHOD/blob/2047f07bc848a1f92fa28790237092cf3d260427/skills/method/bmad-build/plan-template.md) · Copyright (c) 2025 BMad Code, LLC · [MIT licence and notices](https://github.com/bmad-code-org/BMAD-METHOD/blob/2047f07bc848a1f92fa28790237092cf3d260427/LICENSE) · [Contributors](https://github.com/bmad-code-org/BMAD-METHOD/blob/2047f07bc848a1f92fa28790237092cf3d260427/CONTRIBUTORS.md)
