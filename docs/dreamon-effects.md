# Authorize one DreamOn correction

`/eng_sk_dreamon implement` and `/eng_sk_dreamon fix` use the same implementation path. A full run may reach that path once per iteration. The runner checks that the current investigation identifies a local repair with `status=REVIEW`, `action=REPAIR` and `implementation_candidate=true`. Research, procedure proposals, reuse and transfer each need a separate decision. A local repair grant authorizes none of those actions. The implementation path takes an existing proposal from the area's `iteration-N/proposals/P-K.json` folder. The proposal stage prepares a review record. It creates no authorization.

The runner pins interrupted work separately from newer findings. Keep the reservation revision and the later correction checkpoint separate. A resume checks the original grant, patch, commit parent, content and ancestry. When delivery fails after the receiver might have accepted a result, check the delivery ID at that receiver before retrying. An unknown acknowledgment leaves delivery pending. Never repeat an effect to regenerate a report. A refused implementation receipt supersedes an earlier proposal readiness warning. The report shows the refusal without the private diagnostic. Inspect the saved receipt for the cause.

## Read retained DreamOn evidence

The local terminal commands `eng_sk /eng_sk_dreamon list groups` and `eng_sk /eng_sk_dreamon list tasks` read one SQLite snapshot. The task listing retains current finding revisions, saved attempt and run evidence, and missing evidence markers. The group listing retains the scheduler's group identity and member pins. For an applied correction, the reader compares the private receipt with the current task revision, saved run ownership and recorded checks. When the private file is absent, a complete guarded receipt retained in the matching run can supply the same recorded checks; conflicting or incomplete evidence remains unverified. The task field `reported_effects` names matching historical run-stage claims and their commit locators without treating those claims as proof. The field `occurrence_of` retains a saved representative link even when the task is closed. A saved receipt describes an earlier operation; the listing does not revalidate the receipt against the present checkout. Use the existing effect handler and grant checks before a correction or recovery.

The task field `current_checks` also shows matching observations from the current project's and receiver session's `REPORTED` work records. Each observation names its finding revision, test, result, source and recorded scope. `reported_pass`, `reported_fail` and `reported_conflict` describe those reported outcomes; they do not prove an unrecorded checkout revision, replace historical proof or grant repair authority. A different finding revision remains visible with `revision_match: false`. When a check supplies a checkout revision, `checkout_match` compares it with Git HEAD without changing the reported outcome; it does not check uncommitted changes.

## Trace a direct report to a scoped correction

Use `eng_sk /eng_sk_dreamon capture`, then `eng_sk /eng_sk_dreamon consolidate engine`. Inspect the original record with `eng_sk /eng_sk_dreamon review engine`. Follow [observation review](harness.md#review-a-previous-correction) for each unresolved cause. Supply the tracked component path, requirement, full Git input revision and conditions in the observation scope. Include applicable constraints as text, an object or an array under `scope.constraints`. For example, use `"constraints": "No disposable installation or installer changes"` or `"constraints": {"edition": "R1", "installation": {"disposable": false}}`. DreamOn includes the supplied constraints in scope comparisons. Include the same constraints when supplying evidence that a remedy applies. A reviewer’s `PASS` entry alone cannot establish that a check ran.

Consolidate again after the investigation changes. The [observation reader](../harness/dreamon_observations.py) checks the project, actor, session, event, journal revision, log reference and observation index. It looks up the known component in the engine map or an existing project target map even when other scope fields are missing. Each scoped finding carries the finding item, `check` value `log.issue`, explicit `kb` value `null` and the original links. When a restriction is unavailable or conflicts with another scope value, the reader keeps the observation under the parent and continues with independent observations. It uses the permitted portion for analysis and requires complete scope evidence before a dependent correction. Inspect `mapping_gap`, `scope_gap` or `observation_gaps` and read the original evidence under the current access policy. When a review supplies a missing scope field, consolidate again to map the completed observation. A reference in a findings file supplies no proof of ownership.

```mermaid
flowchart TD
    A["Reader checks the owned journal link"] --> B["Reader retains permitted scope and records gaps"]
    B --> C["Reader maps a known tracked component"]
    C -->|Complete scope, reported cause and no prior remedy| D["Reader projects the scoped finding"]
    C -->|Missing or conflicting scope| E["Reader retains the observation under its parent"]
    E -->|Review supplies missing evidence| B
    D --> F["Consolidation updates the current projection and retains earlier evidence"]
    F --> G["Effect handler checks the current finding, grant and replay"]
```

For example, two different direct reports can identify the same failing comparison in the same component, revision and operating conditions. Each can also report a separate defect. DreamOn counts the distinct reports for that comparison, keeps the other defects open and refuses to count a repeated submission twice. The single-target generic rule requires at least two occurrences. A later recurrence can reference a prior commit when the private receipt confirms the earlier scope and checks. A correction claim alone supplies no independent check.

Complete the scoped finding’s investigation with its own `finding_revision`. Include the risk in `investigation.remedy.risk` along with costs, expected gain, counterexample, protected behavior, independent check and recovery. Use the same observation scope. Run `consolidate`, `analyse`, then `propose` for the relevant area. The review record gives the first evidenced cause and compares the remedy with leaving the behavior unchanged. An open proposal cannot reach the Git effect.

Create or identify the authorized correction checkpoint before verifying the proposed patch. Run the [engine proposal procedure](../kb/IMPROVEMENT-LOOP.md#issues-of-the-project-log) through `propose` for this single finding. The patch can change only the named component. The checkpoint must preserve the input tree. All four test sources must already exist and stay outside the patch. Inspect the proposal and obtain a grant for that exact checkpoint. Only `/eng_sk_dreamon implement` or its guarded equivalent can apply or reconcile this journal correction. The lower-level apply commands refuse it. After a successful replay the private receipt identifies the project, observation links, scope, checkpoint, test methods, isolation mechanism, outcomes, reservation where applicable and result commit. DreamOn closes only the corresponding finding.

## Prepare and authorize a scoped correction

Keep the original receiver session. After the DreamOn run records the selected finding and applicable helper return, use `eng_sk /eng_sk_dreamon prepare ITERATION PATCH failure=TEST`. Use a project-relative patch path and a unittest method that reproduces the failure through the ordinary entry point. Add `unaffected=TEST`, `counterexample=TEST` or `caller=TEST` when the proposed change needs that evidence. The draft identifies the finding revision, current Git checkpoint, affected files and test roles. For a project finding without a knowledge base, the draft records `kb` as `null`. Authorization rejects a draft that names a different knowledge base. Keep the affected paths clean at the checkpoint. Git must ignore the proposal directory. If preparation reports that Git does not ignore the folder, check the reported path with `git check-ignore -v -- PATH` before retrying the same iteration. An existing protected test must stay outside the patch. A new failure test can accompany the correction when the sandbox can run that test against the old code.

Open the trusted local `eng_sk menu` and enter `/eng_sk_dreamon authorize PROPOSAL` using the draft's project-relative proposal path. The menu shows the exact scope, hashes and current policy before the owner confirms the grant. An existing identical grant resumes without another confirmation. This command stores a private grant for the original iteration. It never gives automatic permission. A change to the scope, input, patch, checkpoint or applicable policy requires current authorization.

Run `eng_sk /eng_sk_dreamon run` in the same receiver session. DreamOn checks the authorized scope, [proves the patch in the files of the project](#prove-a-patch-in-the-files-of-the-project), rechecks authority and commits the exact affected files. A sandbox or authority failure keeps the draft available. A matching receipt lets DreamOn recover a commit after interruption without repeating the effect.

## Record the owner's grant

The owner places `dreamon-authority.json` in the private Engineering Skills state directory for the project. The DreamOn database `dreamon.sqlite3` stands in the project, at `_local/statistics/dreamon.sqlite3`. Use a regular file owned by the current user with mode `0600`. Store a single JSON object with these fields.

| Field | Value |
|---|---|
| `version` | `1` |
| `area` | `engine`, `project`, or `knowledge` |
| `item` | The exact finding item |
| `revision` | The current finding revision from `/eng_sk_dreamon review` |
| `head` | The full current Git commit ID |
| `policy` | The SHA-256 from `harness.dreamon_effect.policy_digest(store)` for the current project and session |
| `expires_at` | The last time before which the grant may authorize a correction, as an ISO 8601 UTC timestamp |
| `automatic` | `true` only when the owner authorizes automatic implementation of this correction |
| `proposal` | Repository-relative path to the saved `P-K.json` |
| `proposal_sha256` | SHA-256 of the proposal JSON file bytes |
| `patch_sha256` | SHA-256 of the sibling `P-K.patch` file bytes |
| `checks` | An object naming four distinct unittest methods from the proposal's test list |

The `checks` object names `failure`, `unaffected`, `counterexample` and `caller`. The `failure` method reproduces the failure before the correction. The `unaffected` and `counterexample` methods protect behavior and must pass before and after the correction. Their sources must exist before implementation and the patch cannot change them. The `caller` method exercises the actual caller of the proposed change. Review the test body to verify that it calls the normal entry point. For example, a controller test calls the controller and checks the resulting stop signal at the limit. The method name alone cannot establish that coverage. DreamOn rejects a class name or an alias of another check such as two references to one test with and without the `tests.` prefix. DreamOn runs all four methods before and after the correction [in the files of the project](#prove-a-patch-in-the-files-of-the-project).

An automatic invocation requires permission for both automatic full runs and automatic implementation in the selected area. A manual invocation can reach the same grant check with continuous operation off. The grant covers one finding revision and one proposal. Updating configuration alone does not grant a Git effect. The bridge supports existing engine and project log issue application and the knowledge proposal application path. A memory finding remains available for review.

## Prove a patch in the files of the project

DreamOn makes no copy and no worktree. It works in the files of the project, one patch after the other:

1. It checks that no file of the patch has an open change. With such a change, DreamOn changes nothing in these files, names them in `missing` and goes on with the next bug. The stop is `file_with_open_change`. The answer stays ready for the next run.
2. It writes the record `P-K.open` beside the patch. The record names each file before DreamOn changes it.
3. It applies the test files of the patch and runs the test of the bug. This test must fail. A patch of test files only runs first against the unchanged files, and `warnings` of its entry in `fixes` says that it changes tests only.
4. It applies the other files of the patch and runs the same test. This test must pass.
5. It commits only the files of the patch. Then it deletes the record.

A patch without this proof leaves the project: `git apply --reverse` takes back this patch only, one file after the other. A change that another agent made during the trial stays. It also stops the commit, because the commit would hold it.

When a process ends during a trial, the next `run`, `implement` or other DreamOn tool that changes the queue finds the record and takes the patch back first. The field `open_patch` of its reply lists the files. `open_patch.left` names each file in which the reverse patch does not fit, with the reason. DreamOn leaves this file as it is. Correct it by hand. The record ends when no file holds a part of the patch.

Another agent can commit a file during the trial, and the commit then holds the patch without a proof. DreamOn leaves this commit and the file as they are. `open_patch.left`, or the reason of the refusal in `missing`, names the file and the commit. Each later start names them again until Git HEAD holds no part of the patch. A person who keeps the change deletes the record `P-K.open`. When the commit is the correction of DreamOn itself, the file keeps the correction and each open change, and the record ends.

The test runs in the sandbox of `kb/loop_sandbox.py`. It reads the project and writes only its own temporary folder. It cannot read `.git`, a path that Git ignores or a file with a private name, for example `tmp/`, `_local/` and `.env.local`. On macOS it sees a path that Git ignores as absent, as in a new clone. So a test that fails only without an ignored file fails here too. It can read the installed packages, and the databases `kb/**/*.sqlite3` and a `.env` that Git tracks. `kb/settings.py` then warns that the values of `.env.local` do not count.

```mermaid
flowchart TD
    A["Open change in a file of the patch?"] -->|yes| B["Name the file, take the next bug"]
    A -->|no| C["Write the record, apply the test files"]
    C --> D{"Test of the bug fails?"}
    D -->|yes| E["Apply the other files"]
    E --> F{"Test of the bug passes?"}
    F -->|yes| G["Commit the files of the patch, delete the record"]
    D -->|no| H["Take the patch back, name the reason"]
    F -->|no| H
    I["Next start after an ended process"] --> J["Read the record"] --> H
```

These programs still make a copy: `kb/engine_loop.py propose` and `apply` by hand, `kb/improve.py`, and the proof of [an earlier correction](harness.md#permission-of-a-run), which needs the files of an earlier commit.

## Apply and recover

The effect handler uses the operation assessment for the exact finding, revision, patch files and patch SHA-256. A conflict in applicable evidence prevents that effect. The handler retains the draft and keeps unrelated cost uncertainty with the economic claim. Read `proposal.assessment` in the private review for the prerequisites, sources and recovery triggers. The guard checks current policy, proposal bytes, permission and replay independently of the assessment.

### Compare first-cause claims

DreamOn retains each applicable explanation under `investigation.field_candidates.first_cause` and reopens its quotation and source digest. When explanations differ, DreamOn checks source records for the same failed operation, input, required output, observed result, protected behavior and proposed effect. For example, two sources can identify the admission rule and the receipt constructor for one unknown outcome. Both sources can support a correction that adds a receipt diagnostic while preserving the original event. A proposal that removes the original event field changes that protected behavior.

A typed first-cause claim can name an owner-registered failure check with `comparison_check`. DreamOn reopens that check's execution receipt and compares the operation, input, required output and observed output under the finding scope. The returned patch must name the same failing test. DreamOn matches each applicable unaffected, counterexample or caller test that the patch names with its registered check. The ordinary guarded replay still verifies the exact patch and those tests.

An investigation can also supply `cause_comparison_sources`, a list of project file and line locators for one JSON object per line. A revision-matched investigation companion can name an exact private locator within the permitted project sources. A source record contains `target` with the finding ID, original `finding_revision` in `revision`, and exact `scope`. Supply `patch_sha256` for a patch or supply `commit` and its immediate parent in `checkpoint` for an earlier correction. Supply `cases` keyed by claim digest. Each case contains the operation identifier and the structured values for `input`, `required_output`, `observed_result`, `protected_behavior` and `effect`. Read the digest keys under `proposal.first_cause_comparison.claims`. A later investigation answer can cite a record using the typed `first_cause_comparison` field. DreamOn checks the quoted JSON against the permitted source and checks that the assignment could read it when issued. DreamOn checks every declared claim condition against the current scope and joins records for the exact effect.

A project log's generic `recorded_first_failing_step` identifies an observation. One specific source-checked explanation can identify the decision behind that observation. DreamOn retains both and uses the ordinary proof for a returned earlier commit. The earlier-commit verifier checks that the commit changes a file of the finding before it defers for comparison evidence. It checks the comparison again after replay. If the matching comparison evidence alone becomes unavailable, DreamOn preserves the completed before and after results under the existing trial identity. Once the evidence returns, DreamOn can reuse those results for the same checkout, finding revision, assignment and returned correction.

DreamOn records `CONFLICT` when the current evidence requires incompatible results or effects for the same operation and input. It records `UNKNOWN` when it lacks a comparison for the current claims or patch. When the comparison is the only blocker, the run records `comparison_evidence_required` and keeps the original assignment and patch untried. The effect handler reopens the evidence at authorization, before replay and before the Git effect. If a comparison disappears during a trial, the handler defers the patch only after it verifies full rollback, the original checkpoint, the current grant and the absence of an effect receipt. The same run continues other eligible selected findings within the current limits. A changed comparison source or a checked answer can reopen the saved patch if the finding, selection and assignment still match. Run the same finding or resume the same selected pass with correction authority. A changed finding revision requires a current selection.

### Replay and recover the authorized patch

An assignment names its role and the claim return fields. The original receiver follows `material.page.continuation` to read further evidence from the same material revision. A returned test definition gives a source locator. Its result comes from a guarded run. An independent reviewer supplies a host receipt from a worker other than the correction author and identifies the protected counterexample.

The assignment review names `patch` and `worker_patch`. If the worker uses its assignment folder, the return names that file in `patch_path` with its exact `patch_sha256`. DreamOn reopens the patch and validates the named test before replay. A sandbox launch failure records `proof_retry` with the original assignment, failed operation and completed checks. Restore the sandbox and resume the same finding. An unchanged checkpoint, finding revision, patch and test permit reuse of the earlier comparison stage. A different checkpoint requires a new comparison and current permission. An uncertain Git effect goes through its original receipt first.

DreamOn holds the project lock. It verifies the grant, the patch and the scope, runs the existing proposal verification, and checks the grant, policy, Git HEAD and file hashes again before applying the patch. It records the authorized verification in a private receipt under `dreamon-effects/` before invoking the Git effect. The existing apply path commits the authorized file changes and records its result. A reported commit does not record owner acceptance or permission to publish.

After replay, the effect handler reopens the current finding before it allows the Git write. If the source disappears during the trial, DreamOn takes the trial patch back and continues independent findings. When a helper identifies an earlier correction, DreamOn runs the failure check before that correction and on the current checkout. The `already_corrected` result records the earlier commit when available and `checked_head` for the passing checkout. DreamOn can process a current failure in the same run using its own failing baseline and passing correction checks.

The runner checks for a private receipt before it selects new work. Receipt presence only signals a possible interruption. DreamOn compares the project, finding revision, scope, reservation, sandbox and check results with the stored record. For a completed receipt it also checks that the correction commit follows the exact checkpoint and belongs to the current Git history. Later commits can change the component. The earlier receipt establishes the historical correction only.

When a call stops before the commit, retry `/eng_sk_dreamon implement` for the same area with current authority. The owner can renew the expiry, policy and permission for automatic use. DreamOn checks those fields again and refuses a different proposal, patch, checkpoint or set of test methods. An early receipt without sandbox proof permits a fresh verification from the unchanged checkpoint only. When a scoped correction left the files of the project and Git history holds no commit with its message, DreamOn deletes its private receipt and reports the refusal. A later run can then check another patch.

When a call stops after the commit, the next call can verify the exact commit against the original receipt and patch. The bridge can report the earlier commit even after the grant expires. It never repeats that commit. If a receipt lacks valid evidence, preserve the files and compare the private receipt, original proposal and Git history before retrying. Independent review remains available. If the current Git HEAD or changed files cannot establish the previous effect, DreamOn reports the condition for review. The next start of DreamOn takes back the patch of a process that ended during a trial. If the sandbox is unavailable, DreamOn takes the patch back and commits nothing.

Run the bound project command through its validated project Python environment. The test launcher checks that the project binding pins the loaded runtime and accepts packages only from the approved environment or Python base runtime. The sandbox mounts the runtime and installed packages without exposing the owning project. If runtime validation fails, restore the project binding or environment before retrying the same correction.

DreamOn uses one elapsed-time budget for both sandbox runs. Each test run uses the remaining time or the existing sandbox test limit, whichever is smaller. DreamOn checks the caller's current budget again before writing the effect receipt and applying the patch. Receipt reconciliation can report an earlier commit after the budget runs out.

### Challenge an assisted fix

Set `requires_agent_review` on the remedy to request a counterexample from the current agent. The response must match the reviewed counterexample and the authorized check. DreamOn replays that check before committing. Setting `independent_agent_required` also requires review. The original host must record dispatch and completed execution for the same assignment, receipt and worker before DreamOn uses the independent return. The assigned check must still match and pass the authorized replay. Neither assistance nor a reply grants permission to apply a fix.

## Review an investigation assignment

The ordinary run saves `pending_assignments` before it releases the project lock. Each entry identifies the original iteration, assignment, stage, finding revision, gap revision, scoped question, permitted evidence references and receipt. The original receiver uses its authorized host capability, with the assigned ID as the stable reconnect key. In the original project and session, use `eng_sk /eng_sk_dreamon review --assignment ID` with the full assignment ID to read the current question, context and return fields without advancing the iteration. A host with lookup permission alone can recover a previously reserved assignment. It cannot reserve a new launch.

Use `eng_sk /eng_sk_dreamon report BATCH_ID` to see the issue decision for each recorded request. DreamOn records the receiver, caller mode, effective limit, occupied places and decision before it offers work. It keeps both request IDs if another session receives the same question. A shared client helper can hold several packet receipts in one place. A host adapter reserves a place for each packet. The batch field `helpers_started` counts packet offers for compatibility. The report calls these offers and displays host execution separately. A client answer can carry a receipt without a host event.

Use `eng_sk record` with the `dreamon_advice` JSON envelope for each host observation. Copy `assignment` and `receipt` from the saved packet. Record `event: "dispatching"` before a new launch. Record `event: "dispatched"` with the observed `worker` handle when the host accepts the assignment. Record `event: "executed"` with that same handle when the host confirms completion. If dispatch becomes uncertain, reconnect at the host using the same stable key before retrying. Record `event: "unavailable"` if the host cannot supply the response. Another independent finding can still advance.

For the worker return, copy `assignment_version`, `assignment`, `revision` and `receipt` into the envelope. Add `outcome` with one of `answer`, `partial`, `discovered_source` or `missing_source`. Put the result in `text`. Use `references` for the supplied locator digests that support claims, and `source` for a discovered project-relative locator. A partial return or missing-source reason can carry no references. The receiver checks the current authorization, finding revision and exact receipt. A duplicate return reads the original receipt.

### Answer each missing item

`review --assignment ID` returns `packet.missing_items` with a definition and an answer field for each item. `packet.material` holds the readable evidence texts, the named passages, the commits, the tests and the search results. Of a `.jsonl` file it holds only the named line, because each line there is another record. A database or another file without text gives only its name and the reason. `functions` holds each function that the finding names in its program files, complete and with its line numbers. `probable_tests` holds the five tests that share the most and the rarest words with the finding, because a test of an earlier correction is often one of them. The words prove nothing, so read a test before you name it. The privacy filter withholds protected lines, and `withheld_lines` gives their count. Add a `fields` object to the return, with one entry for each item that has a source:

```json
{"outcome": "answer", "text": "The comparison excludes the limit.",
 "fields": {
   "first_cause": {"value": {"step": "calculation", "text": "The comparison excludes the limit."},
                   "source": "log:1:1", "quote": "leaves out the exact limit"},
   "protected_behavior": {"value": "The pump runs below 60 N m.",
                          "source": "pump/limit.py:2", "quote": "return torque > 60"}}}
```

| Source | Form |
|---|---|
| Project log record | `log:SEGMENT:LINE` |
| Project file | `FOLDER/FILE:LINE`. The quoted text starts on this line. |
| Commit in the current history | `commit:HASH`. The quoted text stands in the message or in the change. |
| Knowledge record | The `knowledge:KB:TOOL:ID` locator from the packet |

DreamOn accepts a file that Git tracks and a file that a record of the finding names. This includes a named file below `_local/`. The reply lists `fields.accepted` and `fields.missing` with the reason for each refused field. An accepted field enters the investigation of the finding. DreamOn opens each source again before it uses the field, so a changed source makes the item missing again. A checked quote shows that the source holds the text. The value stays a helper statement without authority. A test run of DreamOn proves the correction.

A source must be older than the assignment. DreamOn records the commit, the last log record and the time when it starts an assignment. It refuses a later commit, a later log record and an uncommitted text. For a file that Git does not track, the later one of the change time and the status time counts. A complete proposal returns to the source check when a source loses its quoted text. With `off agents`, DreamOn uses no saved answer.

The packet holds each line of the evidence. A word, a value such as `password=VALUE` and the start of a key hide nothing. The list `warnings` of `material` names each line that can hold a private value with `field`, `line` and `reason`. `field` is the locator of a record, a commit or a test, or the name of a file, and `line` is the line of the file. For a record, a commit or a test, `line` counts from the start of its text. A mark of the owner such as `private` still withholds its part. A private folder gets the same check in each form of its name.

A word such as `token`, a path or a value such as `password=VALUE` refuses no answer. DreamOn stores the complete answer. The list `warnings` of the reply names the field, the line and the reason. The reply for a repeated answer gives the same list. It adds the found word for a line that only names such a word or a path. A field of the answer without a use of its own stays in `other_fields` of the stored answer.

When another open finding reports the same first wrong decision, the helper can return `fields.same_cause_as`. Set `value.finding_id` and `value.revision` to the other finding's ID and revision from DreamOn review. Set `source` to the file and line of the decision and `quote` to the exact source text. Both findings must name the source file and have the same area, component, check and knowledge base. DreamOn checks the quoted source and both finding revisions during consolidation. The queue retains each finding and lists the second report as an occurrence when no active work holds that report. A changed revision or unavailable source removes the helper link during consolidation. Existing consolidation rules may still group the reports when their evidence meets those rules.

### Retain a cause group and its member revisions

DreamOn consolidate writes a receipt in `finding_groups` for each consolidated cause with more than one finding. The receipt pins the area, representative, group revision and each member's finding ID and revision. The writer attaches the group ID and name to that receipt. The membership revision covers the representative and the member pins in sorted order. The existing receipt keeps its original revision for earlier attempts and reports.

The writer carries a group ID forward when the earlier receipts and the current scheduler partition identify one continuing group. When the evidence associates several earlier groups with one partition, or one earlier group with several partitions, the writer keeps the earlier IDs and their receipts. A partition whose exact receipt already has an ID keeps that ID. A new partition without one continuing ID gets its own ID after complete consolidation. The writer preserves earlier evidence when an input is unreadable and leaves the ID of a changed membership empty when the input gap prevents continuity.

When a report disappears, consolidation keeps the finding and records `current source report` in the task listing. The group listing shows `current: null` for a group with unresolved membership. An exact selection leaves that group incomplete. Independently supported tasks can continue using their current sources. Restore the report and run `consolidate` again to recover membership. When a source explicitly marks a finding obsolete, or when a current journal projection covers every original observation link, consolidation records the disposition or replacement and retains the earlier finding and group receipt. The source disposition records the queue change. The guarded checks establish the effect of a software repair.

The writer takes a task name from the first readable observation statement, the recorded cause, or the finding text under the same rules as DreamOn review. A group uses its representative's name from the pinned revision. The writer leaves a missing name empty. Finding and group hashes identify their objects within the database's stored project namespace. Moving the database preserves the namespace.

### Reconsider a justified no action

Consolidation lists the distinct references of linked reports in `same_bug`, including reports with the same cause key. If a primary finding has a `NO_ACTION` proposal, the next eligible run compares its current log references with those from the previous review. For example, if the primary finding already has reference `1:1` and a linked report adds `1:2`, the run reconsiders the primary once and the local search includes both references. The next run skips that reconsideration if the review covers both references. Report membership supplies evidence for investigation. A correction still needs its own proposal, permission and proof.

If the investigation fails, DreamOn preserves the last completed decision and continues with independent findings. Restore the missing source and repeat the run. The review records the distinct log references it examined and lists any unreadable references under the project log search. An unreadable new reference remains eligible for reconsideration.

```mermaid
flowchart TD
    A["Consolidation collects linked report references"] --> B["Run compares references for the NO_ACTION proposal"]
    B -->|new log reference| C["Run reconsiders the primary finding"]
    C -->|completed review| D["Run records the covered references"]
    C -->|investigation fails| E["Run keeps the previous decision and continues independent findings"]
```

A partial answer leads to a new question for the items that stay missing. DreamOn reads at most three typed answers for one finding revision. The request then has the outcome `answer_limit`. Findings with the same cause, component and check can use one answer.

When a DreamOn run needs a correction, the assigned worker can return a draft with its investigation or proposal. Use `review --assignment ID` to see the optional `correction_format`. The worker changes no project file. Save the unified diff at the indicated project-relative `tmp/ID.patch` path. Return an `answer` or `discovered_source` with the affected `source`, a concrete `counterexample` and a `correction` object containing the full Git `checkpoint`, `patch_sha256` and `checks` keyed by test role. Include the failing unittest as `checks.failure`. When a commit already holds the correction, return an `answer` with `already_corrected` in place of `correction`. The test must not pass on the commit before, with the test files of the correction. When the commit changed test files only, the old test runs there. `already_corrected` holds the complete `commit` hash and the `test` of this commit, and the `source` (`FILE:LINE`) and the `quote` of the line of present code that stops the first failing step of this finding. Without a right quote the reply gives a warning that names the finding, and the work goes on: the test decides. A test closes only the finding of its answer, also when another finding names the same test.

A run with a [permission for corrections](harness.md#permission-of-a-run) tests the returned patch and commits it. The commit names the wrong behavior from `counterexample` and the change from `text`. When one of these texts holds a private value or an object ID, the commit names the changed files only. The named failure test must fail before the patch and pass after it. DreamOn makes short iterations: the trial runs [in the files of the project](#prove-a-patch-in-the-files-of-the-project). It holds the test of the bug only, and no other test of the changed files. The last line of the commit says `Other tests of the changed files: did not run.` A separate test campaign can read this line. When the test does not pass after the patch, the trial ends, the reason gives its error, and the run goes on with the next finding. DreamOn writes the exact grant of this patch itself and names the run in it. When another agent commits other files during the trial, DreamOn tries the patch again on the new Git HEAD. The rest of this section applies to a run with `--fixes 0`.

On resumption, a DreamOn run with proposal assistance on can prepare the draft when the finding still needs evidence. DreamOn checks recorded worker execution, reopens the source, compares the patch digest and checkpoint, then uses the same scoped preparation procedure as `prepare`. Inspect the iteration’s `correction` for the draft path or refusal. Review and authorize the exact proposal through the existing menu. No worker return authorizes application.

After a lost response, repeat `eng_sk /eng_sk_dreamon run` in the original session with the same trusted helper integration. DreamOn processes independent eligible work first. When no other candidate remains, it checks the saved assignment against the current finding and permission, then asks the host for the original result by assignment ID. If several helpers have pending results, DreamOn first selects an eligible iteration with the fewest ordinary reconnect selections. It saves that count before contacting the host. For example, when a lookup for A returns nothing, a second ordinary run can retrieve B while A remains pending. The selection count measures scheduling decisions. Only the host can confirm worker execution. Use `--finding FINDING_ID` to select a specific finding. Without an adapter, an idle result can still leave open questions in `review`.

Run the ordinary command again in the original session. DreamOn resumes the same iteration, reopens applicable sources and records which stage reads the contribution. Source availability establishes only that the reader reopened its bytes. Evidence of the claim and effect still needs the applicable check. The original receiver acknowledges the returned result by recording `event: "received_result"` with matching `iteration`, `delivery_id` and `delivery_digest` in the same envelope. Read the iteration's `report` for the durable delivery ID if the acknowledgment goes missing. Repeating the acknowledgment does not repeat the correction.

```mermaid
flowchart LR
    A["Ordinary manual DreamOn run"] --> B["Save current assignment and release lock"]
    B --> C["Original receiver uses its authorized host"]
    C --> H["Select the least retried eligible iteration and look up its original assignment"]
    H --> D
    C --> D["Host records execution and typed return"]
    D --> E["Runner resumes the original iteration"]
    E --> F["Reopen evidence and check scoped correction"]
    F --> I["Prepare a checked worker patch as a draft when supplied"]
    I --> J["Owner reviews the exact proposal before verification and application"]
    J --> G["Original receiver acknowledges durable result"]
    F --> G
```


A typed run reads available helper answers and processes eligible work before it waits. When the run has committed its requested number of corrections and no candidate remains, it ends without waiting for unanswered helpers. It retains open assignments and reports pending work. For example, after a run with `--fixes 1` commits one correction, a later helper answer remains available to the same receiver session. Run `eng_sk /eng_sk_dreamon run` again to process that answer. If the run has not reached its correction allowance, its configured helper wait still applies.

### Start the helpers after a typed run

The prompt hook starts `/eng_sk_dreamon run` as its own process and gives the client agent the run ID and the commands. The agent reads the waiting assignment IDs in the field `helper_assignments` of `/eng_sk_dreamon status`. The field `helper_groups` names the group of each ID with its reason, for example `same file: kb/loop_cleanup.py`. The first reason that joins two findings decides: the same message without a cause, the same function, the same file, the same workflow report. A name is a function only when a program file that the finding names defines it. A file with more than 40 findings joins none of them. An assignment without a partner stands under its own ID. For each group, up to the `--helpers` number, the agent starts one plugin agent `engineering-skills:dreamon-helper` and gives it the IDs of this group. So one helper reads a file or a report one time for all its findings. It takes one assignment after the other. Each assignment gets its own answer and its own test, and DreamOn runs each test. A free helper takes the next assignments of its group or the next group. After a correction with many turns, a new helper starts, because the earlier texts of the old one cost more than a start. A client without this agent uses a subagent, or does the work itself. The helper reads each packet, records its typed answer with `eng_sk record` and returns the accepted and missing fields. The run takes the answer and saves the next assignment while it works. After the end of the run, the agent runs the command again only for a later answer. The agent definition names no model. Its instructions limit the writes to the patch file and to `tmp/ASSIGNMENT_ID/`. The tool list of the definition does not enforce this limit.

```mermaid
sequenceDiagram
    participant U as User
    participant H as Prompt hook
    participant A as Client agent
    participant W as Helper
    participant R as DreamOn run
    U->>H: /eng_sk_dreamon run
    H->>R: Start the process
    H->>A: Run ID, commands
    A->>R: status
    R->>A: Assignment IDs
    A->>W: One helper for each group, with its assignment IDs
    W->>W: review --assignment ID
    W->>R: eng_sk record (dreamon_advice)
    R->>R: Test the patch before and after, commit
    R->>A: Next assignment IDs
    A->>R: status
    R->>A: Commits, examined, total, stops
```

## Record a memory proposal decision

Use `/eng_sk_dreamon memory-decision ITERATION accept` or `reject` in the trusted terminal after the original manual memory iteration has reached review. The terminal checks the original receiver, current proposal revision, decision and authority. The approved operation records the decision in the existing proposal journal. It does not activate a memory rule. A repeated request returns the same record. A different existing decision remains in the journal and blocks the write.

## Run and resume an exact repair selection

Use `eng_sk /eng_sk_dreamon run --group group_1` for one retained cause group, or `eng_sk /eng_sk_dreamon run --task task_1 --task task_2` for exact tasks. Each selector accepts the same name, readable ID, full hash or unique hash prefix as the [list commands](#read-retained-dreamon-evidence). Use `id:` or `hash:` to identify a known object when missing names prevent an unqualified match. The reply reports each selector, its candidates and any gaps. When every selector lacks an exact result, DreamOn starts no repair or helper.

DreamOn saves each selected finding revision and its scheduler representative before it attempts a repair. `selection` gives the original scope. `selected_tasks` gives each member's current outcome and any matching repair or closure evidence. When consolidation changes a member revision or representative, DreamOn leaves that member pending and continues independent eligible work. The current run's grant and repair checks still govern each effect.

Use the reply's `resume_command`, for example `eng_sk /eng_sk_dreamon run --resume 0123456789abcdef0123456789abcdef`, in the same project and receiver session. The saved pass supplies the original revision and membership pins. Use `status --pass PASS_ID` to poll that pass for helper assignments. Before repeating an effect, DreamOn checks the prior iteration and private effect receipt. A repair that shares files with an unrelated open trial waits for that trial's recovery.

## Choose a focus for a run

`eng_sk /eng_sk_dreamon run --focus TEXT` takes only the open findings that match TEXT. The order stays: the level first, then the number of findings of the same cause. The option can stand several times, and a finding that matches one TEXT belongs to the focus.

- A level: `critical`, `high`, `medium` or `low`.
- A log reference, an ID of a finding or another reference of its evidence, for example `401:76` or `bug-log-36`.
- A file or a folder of the project, for example `kb/model_worker.py`. The finding names it as its component or in its text.
- Other words. Each word stands in the ID, the item, the component, the check, the knowledge base or the text of the finding.

`eng_sk /eng_sk_dreamon review --focus TEXT` lists the same findings with ID, level, file and one sentence. It writes nothing. Both commands use the function `focused` in `harness/dreamon_levels.py`.

`eng_sk /eng_sk_dreamon review --focus TEXT --material` adds `sheets`, one for each group of these findings. A sheet holds the text of each finding, then each named function and each probable test one time. Use it when you prepare the answers before a run. `rules` states what a sheet does not prove: each finding needs its own answer and its own test, and a finding with a similar text proves nothing. The command writes nothing.

DreamOn consolidate reads the project log at the start of the run, so a new log entry can belong to the focus. A log entry with the `case` of a finding and the outcome `fixed` or `obsolete` ends this finding, also when the loop file still holds its row. When no open finding matches, the run examines nothing, starts no helper and names the next step. A focus stays with its run. DreamOn saves no setting.

The field `focus` of the reply and of `last_run` in the status holds the result: `corrected` with each commit, `closed`, and `open` with the reason and the action for each finding. `open` holds at most 100 findings, `open_total` counts all, and `rest` names the command for the complete list. `without_finding` names each TEXT without a finding.

## Stop and reconcile an iteration

The original receiver can record `event: "stop_iteration"` and `iteration` in the `dreamon_advice` envelope. DreamOn blocks further launches and effects for that finding revision and returns any pending host worker handles to the original receiver. The receiver uses its host to cancel those workers when the host supports cancellation. Use `event: "recover_stop"` with the same iteration to inspect the saved effect state. This readback can report an existing verified commit or memory decision, a missing effect receipt, or an interrupted effect that needs reconciliation. It never repeats an effect. Independent findings can continue.

The runner reads local results before building the proposal. When a helper names a source, DreamOn reopens it before rebuilding the proposal and records the source digest. A readable source alone does not establish a causal check.

An embedding client can pass its trusted adapter to `harness.cli.main(["/eng_sk_dreamon", "run"], dreamon_host=adapter)`. The client supplies the adapter in memory. A prompt or project file cannot select a worker executable. Single manual stages can use this adapter. Status, review, reservation and automatic rounds never use it. A standalone command without an adapter still returns a handoff.

On Linux and macOS the invoking client can pass one end of an unnamed, connected Unix stream socket pair to the installed launcher. Set `ENGINEERING_SKILLS_DREAMON_FD` to that inherited descriptor (3 or higher). The launcher passes it only to `scripts/eng_sk.py`. The command checks the peer user ID and removes the variable before starting work. If the OS blocks peer inspection, the command falls back to the saved handoff.

Exchange one newline-terminated UTF-8 JSON object per request and reply. Each request carries `version` 1, `project` (project key), `assignment` and `method`. Launch adds `packet`, cancel adds `worker`, and lookup uses the assignment alone. Echo version, assignment and method with a single `result` containing the observation or cancellation boolean. Reply within 10 seconds and 1 MiB. Return a dispatch observation promptly for long work. After a lost launch reply, use the same assignment for lookup.

When a controlled milestone needs assistance, the runner saves the pending assignment and releases the project lock. The milestone remains in `started`. Use the original receiver and the same reservation for explicit recovery. A lost launch response requires a lookup by assignment ID. Recovery checks the original finding revision and resumes the same runner after the return. A partial return supplies evidence only. Verify it independently before accepting a conclusion.

An authorized host integration can supply a callable adapter to the DreamOn run or isolated assistance stage. The adapter exposes `launch(packet)`, `lookup(assignment)` and, when supported, `cancel(assignment, worker)`. DreamOn releases its project lock before invoking the host. A launch or lookup returns an unavailable, dispatched or executed observation. An executed observation may include the typed return. An uncertain launch keeps the same assignment and requires reconnect before another launch. A stop prevents a new launch. When the host has reserved dispatch and lacks a worker handle, the stop handler can look up the assignment. DreamOn asks the host to cancel a pending worker by its exact handle when the host supports cancellation. If the worker already finished, DreamOn records execution and keeps the stop in force. The installed command can return the saved handoff to the current host when no callable adapter is available.
