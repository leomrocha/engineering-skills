# Changelog

## Unreleased

### 0.6.033

- DreamOn accepts a stop for the run ID that the prompt reports while the child process starts. The run preserves queued findings for the next run.

- DreamOn compares first-cause claims for the exact patch or earlier commit and its parent. It preserves applicable explanations, refuses effects that conflict with the evidence and defers dependent operations when only comparison evidence is missing. Valid evidence can reopen the same saved operation.

- Execution-status replies check the requested period, or the current session by default, against an independent task inventory. The writer uses the same checked table for standalone status reports and for status inside another answer.

- Delegation workers can use `eng_sk delegate --build-return` to construct a six-field draft with separate diagnostics. The builder preserves observed evidence without automatic readback when it lacks an independent pin. Coordinators check the draft with their own receipt through `eng_sk delegate --check`.

- Prompt routing retains normalized discipline keyword matches before ranking for owner-scoped retrieval. The hook preserves available advice when private continuation fails.

### 0.6.032

- Logbook candidate can find committed entries by exact event ID and identify unreadable ranges.

- Logbook groups reopen a defect when a new entry reports a return of the same case without an outcome. The group retains the earlier state in the defect history.

- DreamOn ends an idle helper wait after it reaches the repair allowance, while it retains unanswered assignments for retry.

- The native commit installer keeps each project's upgrade stage and receipt in private user state outside the project, so the upgrade can apply and the return command can restore the prior runtime.

- DreamOn rechecks findings before a Git repair, retains unavailable reports and group history, and records the checkout that confirms an earlier correction.

- DreamOn retains text and structured journal scope constraints, maps known components, and continues independent findings when an observation has unavailable or conflicting scope evidence.

- DreamOn task listings show same-session reported current check outcomes alongside historical proof and retain revision mismatches.

- DreamOn task listings expose revision-matched historical effect claims and retained representative links while keeping missing proof explicit.

- The delegation request parser recognizes applying an addition to a file as an edit request. The [installer assignment procedure](docs/harness.md#name-installer-outputs-before-applying-a-preview) names exact outputs from the preview before apply.

- The delegation checker distinguishes independently verified concurrent writes from worker effects and keeps missing attribution and stale input checks visible.

- DreamOn runs exact group or task selections and resumes them from their saved pass. The pass retains the original finding revisions and representative mappings.

- DreamOn lists retained cause groups and tasks in a read-only project snapshot, with exact selectors, revision pins and evidence gaps.

- DreamOn stores readable task and cause-group IDs, names and full object hashes alongside finding and membership revisions. The database writer adds the fields to earlier databases and preserves their saved findings and receipts.

- DreamOn drafts recommendations from partial evidence, records operation-specific prerequisites and continues independent findings after a correction or capture gap. Batch reports retain finding and helper coverage, exact continuations and the recovery operation for a saved proof or local report.

- DreamOn continues with verified project-log ranges after a damaged segment, reuses compacted ranges on retry, and preserves unreadable run receipts and their effect ownership.

- The capture collector recovers earlier failure report links by exact event ID and continues independent collection while unavailable or conflicting evidence keeps a report link pending.

- Add an interruption report for failed, blocked and stopped work. Include the decision row only when a decision is necessary.

- Update execution-status reports to use one eight-column task table, with separate completed work, remaining work and problems.

- The cached classifier evaluates supplied task context separately from request text and reports advisory context scores.

- The prompt hook keeps original character spans, checked task and plan references, every classifier score and coverage continuation in a scoped message interpretation. Bounded routes and route-source fallbacks expose an access reference while keeping private prompt text out of visible instructions. Presentation corrections no longer cancel work, and deterministic stop rules recognize unambiguous work stops in Spanish, Japanese, Ukrainian and Chinese.

- The prompt hook updates earlier-work omission counts after final delivery fitting and retains the recall command. Standalone acknowledgments stay silent when the journal cannot supply context.

- The prompt hook reads complete active requests for word suggestions, separates a bare chat stop from a global stop, and uses cached classifier weights without training. The classifier reports batch coverage and continuation to its caller.

- Engineering Writing, Controlled Language and Format provide a shared communication review, report examples and BMAD document guidance in the package.

- The DreamOn database of each project stands in `_local/statistics/dreamon.sqlite3` of the project. No program reads the earlier file in the state folder, so move an existing file to the new place.

- `eng_sk recall --source helpers` also gives the [programs of the computer](reference/client-setup.md#find-the-programs-of-the-computer) and the libraries of `pyproject.toml`. Project setup names each absent program of the new table of `pyproject.toml` with its installation command, and `eng_sk programs` repeats the check.

- `eng_sk recall --source helpers` also reads `_local/tools/`, `.sh` files and Python programs without a function, shows equal code one time, gives the instruction on reuse as `reuse` and [records each search](docs/harness.md) in `_local/tools/searches.jsonl`.

- [`kb/ontology.py load`](kb/ONTOLOGY.md#load-a-record-with-an-error), `load --per-record` and `kb/build.py import-batch` write a record with an absent or a wrong value, with its reason in the column `check_errors`. Before, they refused this record. The reply key `incomplete` names it, and the log line has the status `incomplete`. `kb/ingest_loop.py` writes an item, a link or a media reference in the same way. It checks each other record with `kb/check_records.py` before the load, and a record that this check refuses stays outside the file. The same record with the correct value completes the row. A file without this column refuses the record as before.

- `kb/build.py mark-batch-ready` names a record with an error in `incomplete_records` of `batch.json`, and no longer in `refused_records`.

- `update-kbs` updates a file whose table `src_fact_passage` has the column `check_errors` from a package without this table. Before, this update stopped with `tuple index out of range`.

- A result that uses a record with an error in `check_errors` [has `information: INCOMPLETE`](kb/RESOURCES.md#read-a-result-that-uses-a-record-with-an-error), and `incomplete` names the record, the column and the reason. The tools `facts`, `fact_record`, `answer_goal`, `consult_case`, `impact` and `search_kbs` and the command `explain` give it. The error can stand in a fact of the proof, in a rule, or in the passage that one of them names.

- `find_rules` and the record kind `rule` show a rule with an error, also a rule without `kind`. `reason`, `answer_goal` and `consult_case` do not evaluate this rule. `reason` names it in `excluded_rules`.

- `export-owl` leaves a value that a record does not have out of the file, and `left_out` names the table, the record and the absent column. Before, one absent label stopped the export.

- A first load into a new file whose table `src_fact_passage` has the key of an earlier version keeps each row. Before, this load stopped with `no column named check_errors`.

- [`kb/table_rules.py --db FILE add-error-column`](kb/RESOURCES.md#give-a-sqlite-file-the-column-check_errors) gives each table of a SQLite knowledge base the column `check_errors`. The file then takes a record that breaks a rule, with its reason. The command compares each row before and after the change, and a failed check leaves the file as before. It refuses a file with a seal, for example `kb/engineering/engineering.sqlite3`.

- A new knowledge base file has the column `check_errors` in each table. A table that a later load adds to such a file gets the column too. `kb/catalog.py restore` and the run file of a case keep the reason of a record. The digests of the source batches, of the ontology rows and of the improvement loop leave an empty `check_errors` out, so they stay equal when a file gets the column.

- The tools `meanings`, `discover`, `get`, `source`, `select`, `evaluate`, `find_rules`, `impact`, `media_record` and `discovery_record` [read a knowledge base in PostgreSQL](kb/RESOURCES.md#keep-a-knowledge-base-in-postgresql). `answer_goal`, `consult_case` and `search_autocomplete` read SQLite only.

- A search in PostgreSQL finds resources, media records and page texts. It finds a statement by its alias, subject, scope, limits and kind, and it takes the filter `language`. A copy of an earlier version gets this with the next `migrate` or `write`.

- With `read` set to `postgresql` alone, `eng_sk recall`, the searches of the harness and the local browser page read PostgreSQL.

- With two active databases, page 2 of a search holds the rows of both. Before, PostgreSQL gave no row for a page with a `snapshot`.

- [`kb/database.py write`](kb/RESOURCES.md#keep-a-knowledge-base-in-postgresql) tests the rules of a table and writes each broken rule into the column `check_errors` of the row. Each table in PostgreSQL has this column. A SQLite file takes such a row when its table has the column. `migrate` and `export` carry the reasons. `refused` names a row whose value the file permits one time, for example a second entity with one IRI. Before, `export` lost this row without a word.

- A hook [reads and writes the team workspace on the server](docs/workspace.md#a-server-without-an-answer). The files `board-cache.json` and `work-cache.json` do not exist any more. Without an answer in `hook_seconds`, 1 second by default, the change stays in `state.json` and the work goes on.

- `kb/update_kbs.py` and `kb/merge_kbs.py` give a file without the column `check_errors` the column and the rules that accept a record with a reason. Both commands write nothing when a record of the result names an absent record. The key `error` names the tables, and the exit code is 2.

- `kb/ontology.py load` adds no row time columns to `src_ingestion_run`, `src_passage_ingestion`, `resource_date_observation` and `kb_merge_receipt`. Before, one load made `kb/ontology-engineering/ontology.sqlite3` and `kb/engineering/engineering.sqlite3` unreadable for the knowledge server.

- A reply shows no empty `check_errors` of a media record or a citation path, and no damaged text of `annotations`.

### 0.6.031

- A knowledge base record that breaks a rule of its table keeps each broken rule in the column `check_errors`. `create`, `load`, a row copy and the media writer keep this column, and the tools `statements`, `passages` and `facts` show the reason. The programs work with a file with or without the column.

- The programs in [`scripts/analysis/`](scripts/analysis/README.md) find two reports of one bug, count the DreamOn records, measure the speed of corrections and study groups.

- A DreamOn correction names a commit of another agent that takes the patch of a trial into Git `HEAD`. A commit that changes tests only closes its finding, and the reply says that it proves no change of a program. DreamOn asks the next question after a refusal that follows another commit.

- DreamOn costs fewer tokens for each finding. An assignment holds only [the named line of a `.jsonl` file](docs/dreamon-effects.md#answer-each-missing-item). [One helper takes all assignments of one group](docs/dreamon-effects.md#start-the-helpers-after-a-typed-run), one after the other, and the field `helper_groups` of `status` names each group with its reason: the same message, function, file or report. A finding whose code a commit deleted waits in [the group `code deleted`](docs/harness.md), and `review --documented` names the commit. No finding closes because of this group.

- A DreamOn assignment holds [each named function complete and the five most probable tests](docs/dreamon-effects.md#answer-each-missing-item). `/eng_sk_dreamon review --focus TEXT --material` gives [one sheet for each group of findings](docs/dreamon-effects.md#choose-a-focus-for-a-run) before a run. An answer that names an earlier correction quotes the line of code that stops the failure of its finding. Without this line DreamOn warns, names the finding and goes on.

- A search in PostgreSQL [names the fields that it does not read](kb/RESOURCES.md#keep-a-knowledge-base-in-postgresql), such as alias, subject and scope, and its outcome is `incomplete`.

- A PostgreSQL server that gives no answer [delays the first call by 10 seconds and each call of the next minute by 1 second](kb/RESOURCES.md#prepare-a-postgresql-server). Before, each call waited 10 seconds.

- `eng_sk recall` names the database that it does not read in `databases` of the source `knowledge`.

- The command hook [also warns before `git pull --rebase`](docs/harness.md), `git pull -r` and `git pull --no-verify`.

- DreamOn gives a helper [no text of a database](docs/dreamon-effects.md#answer-each-missing-item) that a finding names. Before, the read of one assignment could use more than 3 GB of memory. The test of a trial sees the project [as a new clone](docs/dreamon-effects.md#prove-a-patch-in-the-files-of-the-project). A commit that corrected a test only can prove an earlier correction. The write of an answer no longer holds the project state during the read of the evidence.

- The knowledge server and the commands [start with a damaged `binding.json`](installers/multiclient/README.md#correct-a-damaged-binding). The package of the client answers with the settings of `data.json`, and each reply warns with the file, the damage and the command that writes the file again. The project runtime and a `run.py` with another digest do not start.

- DreamOn [proves and commits a patch in the files of the project](docs/dreamon-effects.md#prove-a-patch-in-the-files-of-the-project), without a copy. It takes back only this patch when the test does not pass, leaves a file with an open change as it is and goes on with the next bug. The next start takes back the patch of a process that ended in the middle.

- DreamOn [counts the stops and the warnings of each function](docs/harness.md) and takes the function with the most stops first. No run takes a permitted stop, such as a missing permission. A log entry ends the count of a function. A refused call of the knowledge server, a refused command of the project log and a file type without a reader count too.

- The project log [stores an entry with a wrong field](skills/verified-improvement/SKILL.md). The value stands in the text as `field NAME: VALUE`, and the reply names each such field. An entry without text or without a valid kind still stops.

- One wrong record stops less work: `consult_case` and `answer_goal` [name a wrong observation in `missing`](kb/RESOURCES.md) and go on, a rule with an incomplete exception loads as kind `case`, and a wrong name in a project catalogue gives a warning. A redirect to another publisher still stops the download of this source, and its record [names the new address](kb/EXTRACT.md).

- `kb/extract.py` [reads `.rst`, `.Rmd`, `.asc` and `.org` files](kb/EXTRACT.md) as plain text and records their type in `text_format`. An `.asc` file with a PGP signature or key stays `unsupported` with its reason.

- The [execution status](skills/engineering-format/SKILL.md#review-the-rendered-record) has two new columns: `What it is` and `Plan`. The skill defines each status word. `READY` names work with a complete plan, and `BACKLOG` names work without one.

- A project can keep a knowledge base [in SQLite, in PostgreSQL or in both](kb/RESOURCES.md#keep-a-knowledge-base-in-postgresql). `kb/database.py` copies it with `migrate`, adds rows with `write` and gives a SQLite file with `export`. The earlier programs for a collection on a PostgreSQL server are out, with the commands `kb/collection_load.py`, `kb/publication.py`, `kb/resources.py storage`, and `backup` and `restore` of `kb/server_admin.py`. The team workspace and the work state keep [their PostgreSQL database](kb/RESOURCES.md#prepare-a-postgresql-server).

- Recognize explicit physical modeling increments and physical model creation in delegation permission checks.

- Carry explicitly requested project-document, helper and procedure candidates in delegated assignments.

- Guide reconstruction of missing geometry from source-linked images, while preserving calibration limits and uncertainty.

- `/eng_sk_dreamon run --focus TEXT` limits a DreamOn run to [the findings that match a file, an ID, a word or a level](docs/dreamon-effects.md#choose-a-focus-for-a-run). The reply names each corrected, closed and open finding of the focus.

- Two marks in a text file [enclose the text of a person](docs/architecture/agent-guide.md#mark-the-text-of-a-person). The Git hook leaves an agent change of this text out of the commit, and it writes a line such as `README.md MODIFIED: HUMAN` into the commit message. The hook asks a person no question: the confirmation at the terminal for `README.md` and the file `readme-edit-approval.json` are gone.

### 0.6.030

- The [command hook](docs/harness.md#command-hook) reads each shell command of an agent in this checkout before it runs. It warns at `git stash`, `git add -A` and similar commands, and at commands that skip the Git hooks, such as `git revert`, `git rebase` and `git commit --no-verify`. It stops `git push`, `sudo` and the loss of a knowledge base file or of the project log, and the second try asks the owner.
- A new project can keep its [work state on a PostgreSQL server](docs/workspace.md): tasks, decisions, goals and reported work. An existing project keeps its local file, and each private record stays on the computer.
- A [team workspace](docs/workspace.md#share-work-in-the-workspace) shares tasks, decisions, handoffs and messages between members with separate rights. `eng_sk recall` and `eng_sk_workspace` read them, and the default shares nothing.
- `kb/server_admin.py` [sets up a PostgreSQL server](kb/RESOURCES.md#prepare-a-postgresql-server), makes a backup and restores it. `kb/collection_load.py rights` gives and removes the right to read or write a collection, and `storage check` reports the state of each server database.
- PostgreSQL [searches and ranks a server collection](kb/RESOURCES.md#prepare-a-postgresql-server). The knowledge server keeps no copy of its tables. A search that reaches `time_limit` gives matches of its mode for up to `rest_seconds` more, and row rules cover the word index and the vectors. The next `load` of `kb/collection_load.py` gives an earlier collection its word index.
- Install [one commit with one command](installers/native/README.md#install-one-commit). The installed version names the commit, and `--return` installs the version that was active before.
- Set no hook time limit of this package in a [Claude Code build](installers/native/README.md).
- DreamOn searches the local evidence of a finding before it asks a helper, gives the helper the readable evidence and checks the source of each typed answer field. A [plain DreamOn run](docs/harness.md) examines each eligible finding, stores an incomplete finding and continues.
- `/eng_sk_dreamon run` as a prompt starts the run as its own process and returns the run ID. No hook time and no fixed knowledge search time limits the run. `/eng_sk_dreamon stop` ends it. A fault of one finding stops only this finding, and `status` lists it. Logging and DreamOn compact work during a run.
- The start of `/eng_sk_dreamon run` is [the permission for its corrections](docs/harness.md#permission-of-a-run). DreamOn tests each returned patch before and after, commits it locally and asks for no grant for each patch. `--fixes N` sets the number of corrections, and the default is 5. `--helpers N` sets the number of helpers at one time. The run waits for the answers and saves the next assignment.
- DreamOn accepts a helper answer only from [a source that is older than the assignment](docs/dreamon-effects.md#answer-each-missing-item). It opens the sources of a complete proposal again before a correction, uses no saved answer after `off agents` and withholds the value that follows a protected line. `status` names `on agents` when the setting holds the assignments.
- A refused correction names each test that fails after the patch. A patch that the commit check refuses gives its reason to the next helper and holds no later run.
- A helper can name [the commit and the test that already corrected a finding](docs/harness.md#permission-of-a-run). DreamOn proves the claim with two test runs and closes the finding.
- The project log opens each folder above it without a list of its names, so the tests of a correction can use a project log in the trial sandbox.
- The trial copy of a correction holds [no settings file](kb/IMPROVEMENT-LOOP.md) `.env` or `.env.*`, so a tracked `.env` stops no test of a correction.
- A test or a script that starts from the source files of a project with an installed runtime writes [no event and no entry](docs/harness.md#capture-workflow-evidence) into the project log.
- DreamOn takes [the bug with the highest level](docs/harness.md#level-of-a-bug) first. One helper gives each cause a level with a reason and a source, and `/eng_sk_dreamon level` changes it. The [bug log](docs/harness.md#bug-log-of-the-project) of a project is an input of DreamOn, and a finding without its source leaves the queue.
- Each writer of the log stores [no private line](docs/harness.md#capture-workflow-events) in the project log, also in the identifiers `event_id`, `case` and `refs`. One long word holds no write.
- The record and the status of DreamOn [name each tool that worked](docs/harness.md#names-of-the-dreamon-tools) with its time, input and result. Only `/eng_sk_dreamon run` has the name DreamOn run.
- `status` names a DreamOn run that waits for another tool, and `stop` ends this run before its start.
- A stopped installation of a commit returns to the version before. A stop signal waits for the end of the step that writes the project runtime.
- `scripts/package.py sections` renews the route sections and their digest after a change of a skill or a profile.
- DreamOn consolidate keeps [one bug for each cause](docs/harness.md#one-cause-is-one-bug) with its occurrences. A run leaves out the findings about knowledge base content and the notes of reports, and `review --documented` shows them, with one entry for each cause and the ID of each finding.
- Two prompts at the same time start [one DreamOn run](docs/harness.md), and both replies name it. A run for one finding waits for its helper and continues with the answer. The stop command ends a wait for the knowledge server, and the owner can confirm a helper question while a run waits.
- The log entry of a failed knowledge request names the class of its error.
- The end of a DreamOn run [gives back its helper assignments](docs/harness.md#start-the-helpers-from-an-interactive-client) without an answer, so another session gets these bugs at once.
- DreamOn takes [no absent name in a test and no denied access](docs/harness.md#permission-of-a-run) as the proof of an earlier correction, and opens each finding again that had only such a proof. Questions and checks that did not run are notes, and two texts after a file name stay two bugs.
- Register `UserPromptSubmit`, `PostToolUse`, `PostToolUseFailure`, `Stop` and `SubagentStart` by default in a [Claude Code build](installers/native/README.md). `--no-prompt-hook` leaves them out. The build also holds the program `bin/eng_sk`, the `eng_sk_*` command skills and three agent definitions.
- Replace the registered Claude Code package with [`build.py install-claude`](installers/native/README.md). It keeps the prior source for `--restore`, restores after `SIGTERM` or `SIGHUP`, stops after an unfinished replacement and lists skipped project installations and separate skill copies.
- Give `instructions` in the initialize reply of the [knowledge server](kb/RESOURCES.md) and mark `search_kbs`, `find_rules` and `get` with `anthropic/alwaysLoad`, so Claude Code loads these three tools without a tool search.
- Answer `SubagentStart` from the [hook command](docs/harness.md), also for a bound runtime that predates the event. A hook failure ends with exit code 0. A route that fails or needs a disabled skill reaches the prompt as context and blocks no prompt. Codex hook calls get the same replies.
- Report the Claude Code hook registration in `/eng_sk_hook status` and `/eng_sk_hook session status`. Run the control for a plugin command name such as `/engineering-skills:eng_sk_status`, and show the command help for `eng_sk COMMAND --help`.

### 0.6.029

- Match natural-language delegation exclusions to whole path components while retaining literal protected targets and global new-file denials; document terminal discovery and the checked return shape.

### 0.6.028

- Distinguish non-authorizing prepared request fields and retrieved records from the current owner's trusted instruction; scope unchanged-object duties to explicit exclusions.
- Identify Pi action-service attachment failures without implying terminal-route failure or granting permission on the independent `eng_sk` terminal route.

### 0.6.027

- Enable the local spaCy request classifier by default. Vector search remains disabled by default.

### 0.6.026

- Route “give an implementation plan” as the planning goal of a compound software architecture request.

### 0.6.025

- Use hyphens in [Pi command skill names](docs/harness.md#project-discovery-and-recovery) and retain underscores in Engineering Skills control commands.
- Register the [Engineering Skills knowledge server](kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server) in Pi for this checkout.
- Record final Pi agent settlement and finalized tool outcomes in the [Pi session view](docs/harness.md#run-a-task-through-pi), and count Pi subagent usage in the parent session.
- Preserve sibling goals during follow-up questions and verify the [source passages used by reviewers](docs/architecture/agent-guide.md#consume-routed-goals-and-paginated-evidence).
- Resume [manual DreamOn work](docs/dreamon-effects.md) under the original assignment and check worker corrections before preparation.
- Distinguish attempts, transport sessions and partial usage in [operation measurements](docs/wave-events.md).
- Resolve branch-local imports and host callbacks in the [project graph](docs/project-graph.md).
- Index technical text, check dates across rule proofs and identify affected passages in [source removal previews](docs/kb-discovery-index.md#preview-exact-discovery-edition-removal).

### 0.6.024

- Verify replacements before retiring old [project runtimes](installers/multiclient/README.md) and check the [local Codex plugin cache](installers/native/README.md) after installation. Keep one previous project runtime in the upgrade stage for rollback.
- Resume [DreamOn host dispatch and checked advice](docs/dreamon-effects.md) under the original assignment. Recover missing [attempt measurements](docs/wave-events.md) by receipt and preview [scoped source impact](docs/kb-discovery-index.md#preview-exact-discovery-edition-removal) before removal.

- Resume a [DreamOn helper assignment](docs/dreamon-effects.md) in the original iteration. Record a memory proposal decision, stop an iteration and inspect the effect without repeating it.
- Rebuild [attempt statistics](docs/wave-events.md) from event receipts. Keep late observations separate from the original measurement.
- Read [goal summaries](docs/harness.md) and expand each goal by reference. Keep available roadmap records when cursor storage fails.
- Preserve [source passages](docs/knowledge-source-intake.md), quotations and equations. Match each [reported quantity](docs/report-evidence-and-wording.md) to its evidence.
- Check the complete [generated commit message](docs/local-generated-commits.md) when recovering a correction.

- Apply the [MIT + No Capture License (MITNC-1.1)](LICENSE) to Engineering Skills first-party software and documentation.

- Preserve route obligations and earlier work when the prompt hook uses a scoped continuation. Reopen the exact interpretation before an affected action. See [launcher guidance](docs/harness.md).
- Follow verified project impact and paired graph links across resumable pages. Request the complete supporting paths for a selected record and restart against current sources when a cursor becomes stale. See [project graph reads](docs/project-graph.md).
- Use a version 1 frontier for forward or reverse Knowledge impact. Scoped rule reviews carry examined rules across pages and report unresolved mandatory conditions separately. See [Knowledge query guidance](docs/kb-search-interface.md).
- Verify the original scoped receipt when returning a DreamOn investigation assignment. A retry preserves the earlier receipt and reports whether it still applies. See [DreamOn assignment receipts](docs/dreamon-effects.md#review-an-investigation-assignment).
- Validate an approved changelog entry and the package, route and lock versions before a release. See [package release checks](contracts/package.md).
- Keep a stop scoped to the affected work. Recheck the authorized worker binding at dispatch and completion while independent work remains available. See [harness guidance](docs/harness.md#read-goal-transitions-and-delivery-state).
- Opt in to complete tracked-source inventory in the trusted terminal. If a project has a limited selection, approve the new scope and refresh its inventory. See [project graph setup](docs/project-graph.md).
- Preserve original outcomes at the measurement cutoff and show late evidence separately. Full cost per verified task requires an independent census and comparable measured charges, including failed work and remediation. See [reporting guidance](docs/reporting.md).
- Use Conventional Commit subjects with the shared local commit service. The enabled repository hook checks the staged candidate and final message and requires fresh terminal confirmation for protected README edits. See [local Git guidance](docs/architecture/agent-guide.md#review-and-write-an-authorized-local-commit).
