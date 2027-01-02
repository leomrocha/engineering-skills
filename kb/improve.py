"""Improvement loop of a knowledge base (kb/IMPROVEMENT-LOOP.md): iteration file, run configuration, state and resume.

Command: uv run python -B kb/improve.py --iteration FILE --run-config FILE --out DIR [--apply-changes] [--no-sandbox]
Command: uv run python -B kb/improve.py apply --proposal FILE [--findings FILE]... [--no-sandbox]
Command: uv run python -B kb/improve.py evidence --check NAME [--item JSON] --findings FILE...
Command: uv run python -B kb/improve.py round --round-file FILE --run-config FILE --out RDIR [--skip TEXT | --close TEXT]
Command: uv run python -B kb/improve.py round-check --round-file FILE --out RDIR [--run-config FILE]
Command: uv run python -B kb/improve.py --root DIR [any command above without uv run python -B kb/improve.py]
Command: uv run python -B kb/improve.py [--root DIR] targets
--root stands before the other words and names the Git repository of the loop, for example the project of a user (default:
the repository of this program). Each relative path of the iteration file, of the round file and of --out starts at DIR.
The program looks for a relative file of an option in the working folder first, then in DIR. The files .env and .env.local
of DIR give APPLY_CHANGES. targets prints the knowledge bases of the project as JSON with the keys kbs, targets and
left_out (kb/project_catalog.py project_targets) and writes nothing.
The options --iteration, --run-config and --out have no default value.
--iteration is the iteration file (section "Iteration file and command" of kb/IMPROVEMENT-LOOP.md).
--run-config is the run configuration: the JSON object with the keys difficulty_levels, agents_per_step and
findings_per_iteration and the optional keys iteration_tests (suite, the default, or kb; check_run_config refuses each
other value), time_limits (run_child) and max_suspects (suspect_commits). --no-sandbox runs the tests of a patch without
the sandbox of kb/loop_sandbox.py, with all rights of the user. --out is the output folder of the loop. DIR lies under
tmp/ or _local/ of the repository, and Git ignores DIR (git check-ignore). --apply-changes sets apply_changes to true for the run. Without the option, the
command takes the key APPLY_CHANGES of .env.local, else of .env (kb/settings.py), else the value false.

The command checks the iteration file and the run configuration before it writes a file. A refused key or a refused
identifier gives the exit code 2. When DIR is valid, the command writes the refusals into DIR/refusals.json (key
refusals, a list of texts) for the report. A call that passes the checks writes DIR/refusals.json with an empty list.
A file of the knowledge base folder, DIR/state.json or .env that the command cannot read gives a refusal with the path
and the line of the file. A path of the iteration file is absolute or starts at the repository root. The command
refuses a held_out file that Git does not ignore (held_out_errors, git check-ignore); a repository without Git gets no
refusal. Each target keeps its own held-out file, and the iteration measures only the file of its own entry. No file
that the command writes for an agent (STEP.json, briefs/K.json, tasks.jsonl, findings.json, selection.json) names the
held-out file or a block of it. The measures and the report keep the held-out counts.

Several targets in one database (section "Several targets in one database" of kb/IMPROVEMENT-LOOP.md): the measures
cover the whole database. Steps findings and close read each finding line of the knowledge base, inside and outside
the target. A closed line of another target that the measures report again gets the status reopened and counts
against the changes: step findings lists the commits since the iteration that closed it (suspects), step close lists
the changes of the iteration (against). Code reverts no change for a reopened line.

Target name (target_name_of): the optional entry key target_name (pattern TARGET_NAME), else the folder name of the
knowledge base, ':' and the first 12 characters of the SHA-256 of the canonical JSON of the key target. The step
context (key target_name), the line of DIR/iterations.jsonl, each file STEP.json of step content-change, each brief
briefs/K.json of step builder-change and the section identity of the report hold the target name.

Rounds (section "Rounds" of kb/IMPROVEMENT-LOOP.md): a round is one pass through all targets of the round file, with 1
iteration per target. The user decides the set of targets; code decides the order. The round file is a JSON object with
the keys seed (integer), launch (integer from 1), rounds (1 to MAX_LAUNCH_ROUNDS) and targets (a list of 1 to
MAX_ROUND_TARGETS different target names) and the optional keys probes and tolerance (check_round_file; another key or
a wrong value gives the exit code 2). RDIR passes out_dir. latin_order builds the order of a round: a Williams square
of the sorted target names (williams_rows), labels and row order from SHA-256 values of the seed, at most ROW_TRIES row
orders for the rule that no round starts with the last target of the round before (key boundary_rule), and for an odd
count of targets the mirror square in each odd block. Command round (round_state): the command prints the maximum
agent count of the launch (rounds x targets x the sum of agents_per_step x the round count of a step) and one JSON line
with the key next: iteration (round, position, of, target, seed) for the first position without a progress line,
round-check (round) when each position has a progress line and the key check of the round is null, launch-complete
when the rounds of the key launch reached the key rounds. The command starts a new round (new_round) only when the
round before has a value in the key check: the next row of the block when the seed and the sorted targets equal the
values of the round before, else row 0 of the next block (a changed seed or set takes the next even block). A launch
below the launch of an earlier round gives the exit code 2. Records: RDIR/rounds.jsonl and RDIR/round-N/round.json
(round, launch, seed, block, row, targets, order, boundary_rule, commit of HEAD, fingerprint, start, end, check,
start_tests) and RDIR/round-N/progress.jsonl (position, target, status done or skipped, kb, out, iteration, report,
reason, at). A new round gets the key fingerprint (tree_fingerprint of the repository). When the store
RDIR/measure-cache/ holds no result of the full test suite for this fingerprint, the command runs the full suite 1 time
(output RDIR/round-N/start-tests.txt, round_start_tests) and stores the result; the key start_tests holds the path of
the stored file, or null. --skip
TEXT writes the progress line skipped with the reason for the current position. --close TEXT sets check to
{"status": "not run", "reason": TEXT} and end when each position has a progress line, and writes the report of the
round (round_report: RDIR/round-N/report.json and report.md with the seed, the order, the commits at the start and at
the end and per position the target, the status, the folder, the iteration and the measures, finding counts and
proposals of its report.json). The output of the command names no target other than the next target.

Generalization check of a round (command round-check, round_check; section "Benchmark knowledge base" of
kb/IMPROVEMENT-LOOP.md): the command works on the last round of RDIR/rounds.jsonl. It refuses (exit code 2) a round
with a position without a progress line. Folder G: RDIR/round-N/generalization/. The round file holds the optional keys
probes (check_probes: a list of probe sets, each with name, kb (a folder with kb.json) and sources (1 to
MAX_PROBE_SOURCES identifiers of its sources.jsonl)) and tolerance (a number from 0 to 1, default 0). Generic changes
(generic_changes): the commits of git rev-list --reverse START..HEAD (START: the key commit of the round) that change a
file whose path_scope is None, without the revert commits of this command and the commits that they revert. Without a
generic change, the status is no generic change, and the command builds nothing. Without probe sets, the status is
unavailable: the command reverts nothing and writes one entry into RDIR/round-N/to-review.md. Check K (from 1, at most
ROUND_CHECKS) has 2 sides: before (the commit START, made only in check 1; a later check takes the side before of check
1) and after (HEAD at the start of the check). code_fingerprint of a side: the SHA-256 of the lines of git ls-tree -r
COMMIT without the files .sqlite3. A side takes the build entries of an earlier side of a round of RDIR with the same
code_fingerprint, the same SHA-256 of the key probes and each build complete (reusable_side, key reused_from). Else the
command copies the tracked files of the commit to G/check-K/trees/SIDE (copy_tracked) and prepares for each probe set
the folder G/check-K/SIDE/NAME/kb/ (prepare_probe): the tracked files of the knowledge base folder without .sqlite3
files, kb.json without the key extractions, and sources.jsonl with the entries of the key sources, each with the
absolute path of its source file and extraction null. Build command, from the repository root: the Python of the
process, -B, TREE/kb/build.py, --db G/check-K/SIDE/NAME/kb/kb.sqlite3, --source-list of the prepared file, --out
G/check-K/SIDE/NAME/build, --max-ocr-agents 1, and --extractions G/check-K/SIDE/NAME/extractions when TREE/kb/build.py
has the option. The command runs each build command 1 time (run_probe_build) and writes G/check-K/builds.json
(sides, and per build the side, the probe set, the tree, the command, the database, the build folder and the state
file). While a build state has another status than complete and G/check-K/end-wait.json does not exist, the command
stops with the exit code ROUND_CHECK_WAIT (3) and names the waiting builds. The driver gives the agent steps to
agents, runs each build again and calls the command again. With end-wait.json, a probe set without 2
complete builds gets the status unavailable. Measures: for each probe set and side, the command writes the profile file
G/check-K/SIDE/NAME/profile.json (name, targets, domain, db, agents false, and the key maps when the map index of the
build folder exists) and runs kb/benchmark.py run of the commit of the round start (round_scorer) with --no-agents and --out
G/check-K/SIDE/NAME/benchmark (run_probe_benchmark), then kb/benchmark.py compare --tolerance (compare_runs). Test
comparison (round_test_counts, benchmark.compare_tests): before, the test record of the round start
(RDIR/round-N/start-tests.json); after, the full suite on the working tree. A count of failures or errors that moves up
and a newly failed test fail the check; a test that passed before and did not pass after gives no result. Status of a
check: failed with a probe set or a test comparison with the move worse; else passed when each probe set passed and the
test comparison has a result; else unavailable (no revert). The key without_result and one entry in to-review.md name
each part without a result. A failed check
K below ROUND_CHECKS reverts the newest generic change that still stands (revert_generic_change: the reverse diff of
its commit, apply_to_repo under COMMIT_LOCK with an explicit path list, message of public_change_message), writes the
proposal RDIR/round-N/proposals/P-K.json with P-K.patch (the diff of
the commit, the subject as the reason, the test modules of its files in the key tests, the scope keys, the round, the
check, the commit and the revert commit) and starts check K+1 with a new side after. A failed check ROUND_CHECKS
reverts each remaining generic change, newest first, and runs no other check. A failed check below ROUND_CHECKS
after which no generic change stands also starts check K+1. The key reverts_done of a check records the end of its
revert step. A new call after a stop of the process runs the open revert step of the last failed check first, ends the
command after a check with the status passed or unavailable, and prepares no check above ROUND_CHECKS. A revert that
fails goes into to-review.md, and the command goes on with the next change. End (finish_round_check): the command removes the folders trees, writes G/generalization.json (status, checks
with their sides, fingerprints, probe results and test counts, the generic changes of the loop (own_commits), the
commits without a record of the loop (foreign_changes, never reverted), the reverted changes, the
proposals), sets the keys check and end of the round in rounds.jsonl and round.json and writes the report of the round
(round_report, section "Generalization check"). A call after the end prints the stored result. An iteration of a round
takes no key generalization; the key generalization of a run outside a round stays.

Iteration of a round: the iteration file holds the top-level key round (an object with the only key dir: RDIR) and 1
entry with the key target_name and without the key generalization (check_iteration_file). The command refuses with
the exit code 2 an RDIR without an open round and a target_name that is not the target of the first position without
a progress line (round_position); the refusal text names only the target of the call. After a run with the exit code
0, the command appends the progress line done (finish_position). A call with the options of a finished position
returns 0 and writes nothing. A complete run of an earlier round with the same options in DIR/state.json starts a new
iteration (next_state). --skip changes nothing in DIR/state.json: after a skipped position with an unfinished run, the
next iteration of the round runs in another DIR. The line of DIR/iterations.jsonl holds the round and the position; the
report holds the round, the seed, the position and the count of positions. No file of an iteration holds the order.

Before the run, the command prints the maximum agent count and the round count of the run. The maximum agent count is
the count of iterations times the sum of the values of agents_per_step times the round count. The round count of a
step is 3: one work round, one review and one fix.

The command writes DIR/state.json after each step: the options of the run (iteration file and run configuration with
their SHA-256, apply_changes), the first iteration of the run, the current iteration, the finished steps with their
status (done, failed, not done) and their outputs. A new call with the same options resumes at the first unfinished
step. A failed step stays finished: the command retries no step. A call with other options and a finished earlier
run starts a new run: its first iteration follows the last iteration of the earlier run, and the key earlier_runs of
the state holds the earlier run. A call with other options and an unfinished earlier run gives the exit code 2.

Iteration N writes into DIR/iteration-N/, and each step into DIR/iteration-N/STEP/. A failure of one step stops no
other step: the command appends the failure to DIR/iteration-N/to-review.md at the moment of the failure, and each step
that needs the output of the failed step gets the status not done. The table STEP_FUNCTIONS holds the code of each
step. The command stops before a step without code (exit code 3); a later call resumes at this step.

Step start (step_start): the command checks that difficulty_levels holds an entry for each task difficulty level of
each task kind of the run (TASK_KIND_LEVELS: the steps of agents_per_step with agents). The command copies
ROOT/kb/checks.json to DIR/iteration-N/start/generic-checks.json and the checks.json of the knowledge base folder to
DIR/iteration-N/start/kb-checks.json. These copies freeze the checks of the iteration. The command creates the Git tag
iteration/KB-N on HEAD (KB: the name of the knowledge base folder) and writes the line of the iteration into
DIR/iterations.jsonl: iteration, kb, tag, commit, start, end (null until step report), input and target as JSON text,
target_name, round and position (null outside a round).
A repository without a commit gets no tag: the command writes the cause into DIR/iteration-N/to-review.md. Before the
run, the command refuses a tag iteration/KB-N on a commit other than HEAD for each iteration of the run without a
finished step start (tag_errors, exit code 2): an earlier run in another output folder holds this tag. For a resume,
step start keeps the tag of the iteration on HEAD and fails for a tag on another commit. The command writes the
content digest of each row of the tables of RECORD_TABLES of the database of the key db, without the columns of
ROW_TIME_COLUMNS (for a table of DIGEST_COLUMNS: only its columns of DIGEST_COLUMNS), into DIR/iteration-N/start/records-start.json (write_records_start; key records of the output).

Step measure (step_measure, function measure): the command runs kb/ontology.py gate (function ontology.gate) on the
database of the key db with the frozen checks of step start, the output folder DIR/iteration-N/measure/, the
competency query file and the expectation file of BUILD_OUT/build-state.json (keys cq_file and cq_expect) and the map
index BUILD_OUT/spans/maps/_index.json with the map root out=BUILD_OUT. The command runs the held-out competency
questions of the key held_out (a competency question SQL file, function ontology.competency) and the tests
(test_command): with iteration_tests suite the tests of the folder tests, with iteration_tests kb the tests of the
folder tests/NAME of the knowledge base (top folder tests). Both leave out the test files of DATABASE_TESTS: their
results depend on the database content, and the gate measures the same competency queries and OOPS pitfalls. Without the folder tests/NAME, the measure of the tests holds ran 0 and a
note, and the command runs no test. The key tests.scope of measures.json holds suite or kb. The command copies the
open_work entries of BUILD_OUT/build-state.json to DIR/iteration-N/measure/open-work.json and writes
DIR/iteration-N/measure/measures.json. A measure that fails gets the value unavailable, never 0, and the key errors
holds the cause. The command writes each failed measure into DIR/iteration-N/to-review.md at the moment of the
failure. The loop reads the build folder and the database and writes into neither.

Reuse of measures (section "Reuse of measures" of kb/IMPROVEMENT-LOOP.md): the command stores each result of the tests
and of the gate in the store RDIR/measure-cache/ (an iteration of a round, key round of the iteration file), else
DIR/measure-cache/ (measure_store). tree_fingerprint(root, skip_suffixes) gives the content fingerprint of the working
tree: the SHA-256 of the sorted lines "PATH MODE HASH" of each tracked file and of each untracked file that Git does not
ignore (git ls-files -s, git status --porcelain -z --untracked-files=all, git hash-object for each changed or untracked
file; a removed file gives no line), without the files with a suffix of skip_suffixes. A commit of an unchanged
content keeps the value, also a commit of a removal. Without Git the value is None. Key of the tests (tests_key): the SHA-256 of the fingerprint without the database files (tests_fingerprint)
of the scope (suite, or kb with the folder name), of the Python version and of the platform. With the stored file
tests-KEY.json without a failure (tests_reusable), the command takes its value, adds reused_from (the path of the stored file) and runs no test; else it runs the tests and writes the file. A
run without the line "Ran N tests" writes no file. Without a fingerprint, the command runs the tests and stores
nothing. Key of the gate (gate_key): the SHA-256 of tree_fingerprint(root, ('.sqlite3',)), of the SHA-256 of the
database file, of both frozen checks files, of BUILD_OUT/build-state.json, of the map index and of the files cq_file
and cq_expect (the text absent for a missing file). With the stored file gate-KEY.json whose first folder still holds
gate.json, the command takes the stored values of gate and competency_queries (their paths name the first folder) and
runs no gate; else it runs the gate and writes the file. A gate result with a check of the status ERROR gets
no stored file (gate_storable). The gate and the held-out questions run in a new process with the present code of the
repository (code_call). A result whose key after the run differs from its key before the run gets no stored file, and
the key not_stored of measures.json names it. An equal key means equal inputs. measures.json holds the key
reused (the paths of the stored files for tests and gate, or null) and the key seconds (gate, held_out, tests: the
seconds of this step, null for a measure that the step did not run). The outputs of the step hold both keys.

Step findings (step_findings): each row of a defect list of the gate (defect_lists), each failing test and each
open_work entry of the build state gives a defect. A finding groups the defects with the same check name and the same
item key (build.item_key). The section open_work of the gate gives no defect. collect_defects reads no held-out result: no finding comes from a block of the held-out
file. The check name of a gate defect is SECTION.NAME.LIST (for example
source.closure.decision_without_review), of a failing test tests.failure or tests.error, of an open_work entry
build.COMMAND.LIST. The cause is content for a gate defect and an open_work entry, unclassified for a competency
question, builder for a failing test. Each message of the list errors of the check derived.check_owl with consistent
false gives a defect with the check name derived.check_owl.errors, the message as item key and the cause content. A
finding of the cause content whose item key is the subject of an imported entity (RecordIndex.imported_subjects: each
asserted fact of the subject cites a passage of a structured source, extraction record build.RDF_CUT, and no meaning
of its entity cites another passage) gets the cause imported (IMPORTED_CAUSE): no agent of the build fixes the content
of a structured source. findings.json and the outputs of the step hold the count imported of these findings inside the
target. The command keeps the findings inside the target (in_target), writes a line of
DIR/findings.jsonl for each and updates the line of a finding that an earlier iteration recorded: last iteration,
count of affected records, and the target name of the iteration in the key targets. A finding line holds the keys
targets (the sorted target names), reopened_by (null, or iteration, step and target_name of the last reopening) and
reopen_count; read_findings reads a line without them as [], null and 0. Step builder-change adds the key cause_text
(the key cause of the change file of the finding). A closed line of the knowledge base that the
measures report again gets the status reopened (reopen: reopened_by with the step findings, reopen_count plus 1),
inside and outside the target. DIR/iteration-N/findings/findings.json holds the findings of the iteration inside the
target with the records that they reach (record_refs) and the key reopened_other_target: each reopened line outside
the target with check, item, targets, closed_by, suspects, suspects_total and suspects_rest
(suspect_commits: MAX_SUSPECTS commits or max_suspects, hash and subject, of git log C..S; C is the commit of the line of DIR/iterations.jsonl of the iteration closed_by, S is the
commit of step start; an empty list when a commit is absent). The outputs of the step hold the count
reopened_other_target.

Step select (step_select): the command keeps the not fixed and reopened findings of DIR/iteration-N/findings/findings.json
without the cause imported that the input reaches (reached_by), orders them by the count of affected records (descending), then by the check
name and the item key, and keeps the first findings_per_iteration findings. An input entry of kind sources reaches a
finding whose records name a document of a source of the entry (RecordIndex.source_documents). An input entry of kind
pages reaches a finding whose records name a passage psg:ID:* with a locator page p.N inside a page or a range of the
entry (RecordIndex.page_passages); a passage without a page in its locator lies on no page. The command writes
DIR/iteration-N/select/selection.json.

Step content-change (step_content_change): the command names the build step of each selected finding with the cause
content or unclassified (build_step_of): the agent step of kb/build.py whose check lists (build.STEP_CHECKS) name the
list COMMAND.LIST of the check name (the last 2 parts), else the last agent step checks. A finding with the cause
builder names no build step. The first build step is the first of these steps in the order of build.AGENT_STEPS. For
each agent step from the first build step on, the command writes DIR/iteration-N/content-change/STEP.json: the
iteration, the knowledge base, the step, its prompt file (build.AGENT_PROMPTS), the database, the build folder, the
input and the target of the iteration, and the key items. The key items holds the items of the input inside the
target: each not fixed or reopened finding of DIR/iteration-N/findings/findings.json (findings inside the target) that the
input reaches (reached_by) and whose build step is STEP, with its check name, item key, cause, count of affected
records, status, records (refs), target and input indexes and the key selected (true for a finding of
selection.json). The workflow script of the iteration gives each agent of the step this file. First build step:
the first build step of the selected findings (first_build_step); when the input holds a source id (kinds sources and
pages) without an entry of BUILD_OUT/manifest.json (unbuilt_sources), the first build step is extract, so that the
steps extract, spans and load give the passages of the new source to the agent steps, and each agent step gets its
file STEP.json; content-change.json holds the key unbuilt_sources. Then the command runs
python -B kb/build.py --rerun STEP from the first build step with the existing options of kb/build.py only: --db,
--source-list, --max-ocr-agents, --short-pdf-pages, --domain, --domain-label and --extractions take the values of
BUILD_OUT/build-state.json, --out is BUILD_OUT. The database of the build state equals the key db of the iteration
file, else the step fails. The command writes the output of kb/build.py into
DIR/iteration-N/content-change/build-rerun.txt and DIR/iteration-N/content-change/content-change.json, and writes no
file into the build folder and no key into the build state: kb/build.py writes its own state. A failure of kb/build.py
fails the step after the files STEP.json exist. Without a selected finding with a build step, the command runs no
build and writes no file STEP.json. Resume: before the run of kb/build.py, the command writes the count of entries of
the key reruns of the build state into content-change.json (key reruns_before). A call after an interruption reads
the content-change.json of the earlier call. When that file names the same first build step and the build state holds
an entry of reruns at the index reruns_before with this step, kb/build.py --rerun ran already: with the exit code 0
in content-change.json, the command runs no second kb/build.py --rerun; else the command runs kb/build.py with the
same options without --rerun, and kb/build.py resumes from its build state (key resumed true). Wait at an agent step:
when kb/build.py stops with the status waiting at an agent step (build.AGENT_STEPS, key next of the build state), the
step waits for the output files of the agents of this build step (agent_wait: the output file of each batch of step
decision-review, else the marker file BUILD_OUT/agent-done/STEP.json): the command raises AgentsPending with the
missing files, and the run stops before steps measure-after, close and report (exit code 3). A later call after a
finished kb/build.py --rerun reads the build state: while an output file of the waiting agent step is missing, the
command runs no build and waits again; with each output file present, the command runs kb/build.py without --rerun
(key resumed true), and kb/build.py continues from its build state. The key build_runs of content-change.json counts
the runs of kb/build.py of the step. When the build state holds the status complete, the command runs no build and
returns the stored summary with the status of the build state, and the step ends with the status done. A build state
with another status than complete keeps the step unfinished (build_wait: the files of the waiting agent step, else the
output files of the windows and recoveries and the marker file of the key next, else the build state file), so steps
measure-after, close and report run only after the status complete. End of the wait: the untracked file
DIR/iteration-N/content-change/end-wait.json (END_WAIT_FILE; the workflow script writes it, the command reads only its
existence) ends the wait of a build with another status than complete: the next call runs kb/build.py when each output
file of the waiting step exists, else no build, and then finishes the step with the keys end_wait, open_units (the
missing output files), build_status and next_step in content-change.json and in the outputs of the step, and with an
entry in to-review.md. The open units stay open work of the build; steps measure-after, close and report run.

Step builder-change (step_builder_change): for each selected finding of selection.json with the cause builder, in the
order of selection.json (number K from 1), the command writes the brief DIR/iteration-N/builder-change/briefs/K.json:
the finding, the paths of the targets of kind files, apply_changes, the change file changes/K.json, the patch file
changes/K.patch, the review file changes/K.review.md, the keys of the change file (CHANGE_KEYS) and the rules of
the agents. The workflow script of the iteration gives the brief to one writer agent, one reviewer agent and one fixer
agent. The line builder-change.K of DIR/iteration-N/tasks.jsonl names the open role of these agents (builder_role,
key role: writer without patch file, reviewer with a patch file and without review file, fixer with a review file,
null with a change file), its input files (key files) and its output files (key outputs). Each call of the step
writes the line again from the files that the agents wrote. The agents change no tracked
file: they write the patch (a unified diff relative to the repository root) and, last, the change file with the keys
finding, patch (the path of the patch, or null for no change), tests (the test identifiers that the change adds or
changes), reason (first line: the change), evidence and cause (one sentence with the file and the behavior that cause
the finding). When the command reads a valid change file, it writes the text of cause into the key cause_text of the
line of the finding in DIR/findings.jsonl (set_cause_text). While a change file is absent, the step waits: the command
writes the briefs, records the missing files in the key stopped_at of DIR/state.json and stops with the exit code 3
(AgentsPending); a later call resumes at the step. With each change file present, the command takes each change: it
copies the tracked files of the working tree into DIR/iteration-N/builder-change/trials/K/tree (a Git repository of its
own), checks the patch there with git apply --check, applies it, runs the tests of the change (the identifiers of the
key tests and the test module of each changed file, change_tests) and the test of the finding (test_items), and removes
the copy; the test output stays in trials/K/tests.txt. The tests pass when at least one test passed and the test of the
finding passed: a skip, or a test that did not run, does not pass (run_tests). A patch that fails the check fails the change (to-review.md). The command applies the change to the
working tree and commits it (apply_to_repo) only when apply_changes is true, each file of the patch lies inside a target
of kind files, the scope of the patch passes scope_errors with DIR/findings.jsonl, the patch removes or renames no table
and no column (schema_reasons), the tests pass and the files of the patch hold no uncommitted change. Else the command
writes the proposal DIR/iteration-N/proposals/P-K.json with the patch P-K.patch beside it (keys PROPOSAL_KEYS) and
records the reasons in the key kept_as_proposal. Code writes the keys scope and kb of the proposal from the files of the
patch (patch_scope), target_name, finding_keys (kb, check, item and cause of the finding of the brief, finding_keys_of)
and cause (the key cause of the change file). The commit stages only the files of the patch (explicit path list, git
commit --only) under the commit lock of the process (COMMIT_LOCK), with the message of public_change_message:
it names the component of the files. The command writes the
result of each change into changes/K.result.json and the summary into
DIR/iteration-N/builder-change/builder-change.json. A resume takes the stored result of a change; a result with the
status applying (an interruption during the apply) gives the status applied when a commit since the tag holds the change
(commit_of_patch: the message, the files and the tree of the patch).

Scope of a change (scope_check): kb_folders gives the folders of the files kb.json that Git tracks or does not ignore
(git ls-files -co --exclude-standard). path_scope gives the folder name NAME of a knowledge base for a file in its
folder or in tests/NAME/, src/NAME/ or sources/NAME/, else None. patch_scope gives ('kb', NAME) when each file of the
patch gives the same NAME, else ('generic', None). Code derives the scope from the files of the patch and never takes a
stored key. generic_evidence gives the lines of the findings files with the status not fixed or reopened, and the lines of
the finding keys with each status, that have the same cause as a finding key (same_cause: the same check name for the
cause content or unclassified, the same check name and item for the cause builder), and the sorted union of their
targets. scope_errors gives an error for the scope generic when no finding key exists or when the evidence holds fewer
than MIN_GENERIC_TARGETS targets; the text names the targets that code found and the rule GENERIC_RULE. One line of the
check LOG_CHECK (an issue of the project log, kb/engine_loop.py) with the same item and at least MIN_OCCURRENCES in its
key occurrences replaces the second target. The key affected of a line replaces none. For the scope
kb, scope_errors gives an error when a finding key names another knowledge base than NAME.

Command apply (apply_proposal): the command reads the proposal file FILE under a folder that Git ignores, checks its
keys (PROPOSAL_KEYS) and refuses a proposal without test identifiers, with files other than the files of its patch or
with a findings file of the option --findings that does not exist (exit code 2). The command reads the findings files of
the option --findings (any count) and DIR/findings.jsonl of the folder of the proposal (the third parent folder of FILE)
when the file exists. Before the trial, the command runs scope_check with the key finding_keys. With an error, the
command applies nothing (status refused, exit code 1). The command checks the patch with git apply --check on the
working tree, then applies it on a copy of the tracked files in the folder P-K.apply beside the proposal and runs the
tests of the key tests and of the changed modules there. When the check and the tests pass, the command applies the
patch to the working tree and commits it (apply_to_repo, commit lock) with exit code 0. When the check or a test fails,
the command applies nothing (exit code 1). The command writes the result into P-K.apply.json beside the proposal, with
the keys scope, kb, targets, occurrences, findings (the findings files) and evidence (the lines of generic_evidence).
A proposal with a finding key of the check LOG_CHECK needs the key replay of kb/engine_loop.py propose with the SHA-256
of its patch, and the command runs the tests before and after the change itself (replay). Before the apply, the command
writes the status applying. A new call after a stop takes the commit of the patch, or reverses the patch and starts again.
DreamOn (before_effect) makes no copy: correct_in_place applies the patch to the files of the repository, runs the tests there
before and after it, and commits the patch or takes it back. The record P-K.open names these files during the trial, and
the next start of DreamOn takes the patch of an ended process back (take_back_record).
A proposal that names two issues of the project log is wrong input (one_issue_error).

Command evidence (main_evidence): the command reads the findings files of the option --findings and prints one JSON
line with check, item, targets (the targets of generic_evidence), lines (the count of lines), occurrences (the count of
the issue of the project log), generic_allowed and reason: targets (at least MIN_GENERIC_TARGETS targets), occurrences
(at least MIN_OCCURRENCES of them) or null. Without --item, the command compares the check name (cause content); with
--item, the check name and the item (cause builder). A findings file that does not exist gives the exit code 2.

Step measure-after (step_measure_after): the measures of step measure again (function measure), with the same frozen
checks of step start, in the folder DIR/iteration-N/measure-after/.

Generalization check (generalization_check, section "Benchmark knowledge base" of kb/IMPROVEMENT-LOOP.md): with the
key generalization of the iteration file (targets: the source files; out: the folder OUT under DIR), step
measure-after runs the check after its measures. The command copies the tracked files of the tag of step start and of
HEAD into OUT/trees/before and OUT/trees/after (copy_tracked), runs python -B kb/benchmark.py run --targets FILE...
--out OUT/SIDE --db OUT/SIDE/kb.sqlite3 --no-agents in each copy (run_benchmark) and removes the copies. Before the run
of a side, the command moves an earlier folder OUT/SIDE aside to OUT/moved-aside/SIDE-STAMP: the run then builds
OUT/SIDE/kb.sqlite3 anew with the code steps of kb/build.py of the copy (kb/benchmark.py, build of the targets); the
build stops before the first agent step and starts no agent. The command writes the
test record of step measure into OUT/before/score/tests.json and of step measure-after into
OUT/after/score/tests.json. The kb/benchmark.py of the tag scores both databases into OUT/SIDE/score (score_side) and
compares both folders (keys scorer, scorer_changed, scorer_files). The check fails when a
measure of M1 to M5 or a test count moves in its bad direction. Else a measure of M1 to M5 with a value in one of
the run folders only, or no measure of M1 to M5 with a value in both run folders, gives the status unavailable. A
measure without entry in both run folders (move not measured: no run had its inputs) or without value in both run
folders (move absent) blocks no result; the key not_measured of OUT/generalization.json lists these measures. Else the check passes. The side builds run the code steps of
kb/build.py only: the check measures no change of a skill, an instruction or a prompt file.
A failed check turns each applied change of the
iteration into a proposal (revert_applied_changes), from the newest commit to the oldest commit: the command applies the reverse diff of the commit of the change
and commits it (commit lock, explicit path list, message of public_change_message),
writes the proposal DIR/iteration-N/proposals/P-K.json with P-K.patch, sets the status proposal in
builder-change.json and changes/K.result.json, sets the result proposal of the task builder-change.K and adds the task
builder-change.K.revert (kind commit, level 1). The command writes OUT/generalization.json with the status failed
before the reverts; a resume of step measure-after with this file runs no benchmark again and takes a revert commit
of the range TAG..HEAD with the message of the revert (commit_with_subject) instead of a second reverse diff. A
benchmark run or a compare that fails gives the status unavailable: the command reverts nothing. The command writes OUT/generalization.json and each failure into to-review.md. Step report
lists the check in the sections changes and proposals, failed checks (status failed) and missing inputs (status
unavailable).

Step close (step_close): the command sets the status of each line of DIR/findings.jsonl of the knowledge base from the
measures of step measure-after (collect_defects). A line whose finding the measures report again gets the count of
affected records and the last iteration; a closed line gets the status reopened (reopen: reopened_by with the step
close, reopen_count plus 1), and the key reopened of close.json gives it the keys in_target (true when in_target on
the record with its references finds a target entry), targets and closed_by. The key reopened_other_target of
close.json lists the reopened lines with in_target false; the key against names the changes of the iteration that
they count against (against_of): content_change (true when content-change.json holds a command of kb/build.py) and
commits (the commits of the applied changes of step builder-change). Code reverts no change for a reopened line. No
finding comes from a block of the held-out file. A not fixed or reopened line whose
finding the measures no longer report gets the status closed and closed_by N, when a measure with a value covers its
check name (measured_by). A measure with the value unavailable closes nothing: the line stays not fixed (key unmeasured of
close.json). Closure check (closure_records): a line with the cause content closes only when each record of its item
cites a passage of src_source_passage whose edition has a row of src_extraction_record. The records of an item are
the rows of kb_meaning of a text of the item, the lexical forms, occurrences, passages, sections, editions and
documents that a text of the item names, and the asserted rows of kb_fact whose subject is a text of the item. When a
record cites no such passage, the line stays not fixed (key without_extracted_passage of close.json with the records without
such a passage, section failed checks of the report). When the item names no record of the database, the line stays
not fixed (key no_record of close.json, section failed checks of the report). The check takes only the records that the
iteration added or changed: a row of the record, or the rows of src_extraction_record of the edition of a passage
that the record cites, have a content digest other than the digest of records-start.json of step start. The digest
of the rows of src_extraction_record takes only the column text_sha256 (DIGEST_COLUMNS): the step verify-extraction
of kb/build.py writes extracted_on, verified_on, tool_version and span_count again on each run. When the
iteration added or changed no record of the item, the line stays not fixed (key no_iteration_record of close.json,
section failed checks of the report); a step start output without records-start.json keeps each such line not fixed and
writes the cause into to-review.md. A line with the cause builder or
unclassified closes by the measure alone. A finding of the measures after the change inside the target without a
line gets a new line with the status not fixed and the target name in targets (key opened of close.json). The command
writes DIR/iteration-N/close/close.json. The outputs of the step hold the count reopened_other_target. Only a measure
closes a finding.

Step report (step_report), cleanup and statistics (kb/loop_cleanup.py, kb/loop_statistics.py): after report.json and
report.md, the command compacts the project log, stores the measures of the key statistics of report.json, checks both
files, writes DIR/iteration-N/report/cleanup-list.json and removes the listed files. A step without its proof stops the
cleanup, and the raw files stay. The class iteration-file (iteration_files) holds the
files of each iteration folder older than the last KEEP_ITERATIONS iterations except KEPT_ITERATION_FILES, the stored
measures that the last KEEP_ITERATIONS iterations did not use (a reuse sets the modification time of the stored file,
touch), the records of build steps that kb/build.py --rerun replaced before the last KEEP_ITERATIONS reruns (suffix
before-rerun-N in agent-done, agent-checks and work/decision-review), and the entries of BUILD_OUT/work/STEP/ older
than the start of the oldest kept iteration (not work/decision-review). The database, the source files and the source
lists stay. An entry of the build folder that is older than the first iteration of DIR also stays (key
kept_before_loop). DIR/iteration-N/report/cleanup.json lists each removed path with its size, its class and its reason.

Step report (step_report): the command commits the database file of the key db (commit_database: explicit path,
commit lock, message chore(SCOPE): iteration N, database of the knowledge base) when the file holds uncommitted
changes, Git does not ignore it and Git is available. The command sets the key end of the line of the iteration in
DIR/iterations.jsonl and writes DIR/iteration-N/report.json and DIR/iteration-N/report.md with the sections of
REPORT_SECTIONS in this order: identity (knowledge base, iteration, tag, commit at the start and at the end, database
commit), input and target, measures before and after, findings opened, closed and reopened, changes and proposals,
failed checks, missing inputs (refusals, unavailable measures, steps failed or not done), tasks (lines of
DIR/iteration-N/tasks.jsonl), cost (agent calls: the tasks of agents; seconds of the tasks and of the
iteration; key measures: per step measure and measure-after the keys seconds and reused of its outputs). The section
findings holds the key reopened_other_target: findings (the list of findings.json, with
suspects) and close (the list of close.json, each with the key against). The section changes and proposals holds the
count reopened_against (the reopened lines of another target of step close). The step needs no other step: a section
of a step without output holds empty values.

Tasks (section "Task difficulty and task size" of kb/IMPROVEMENT-LOOP.md): the command writes each task into
DIR/iteration-N/tasks.jsonl (record_tasks): task_id, kind, difficulty_level, task_size, actual_size (values with
units), agent (the agent configuration of the key difficulty_levels of the run configuration for the level), origin
(runtime: a runtime fact gives the level or the size; prompt: the prompt file gives both; initial: the constant
BUILDER_CHANGE_INITIAL gives both; code: a step of code), result, seconds, started, the work file (file) and the
output file of the task (done_file). A task of an agent without an agent configuration gets the key error, and the
command writes it into to-review.md. Task size (task_size): 1 for 1 to 100 items, 2 for 101 to 250 items, 3 for more
items. The command sets the level and the size from runtime facts:
- each code step of CODE_STEPS (run, code_task): one task with the task_id and the kind STEP, level 1, size 1, the
  actual size from the counts of the outputs of the step (CODE_STEP_UNITS renames a key to its unit), the agent of
  the entry 1 of difficulty_levels (or null, without error), the result done or failed and the seconds of the step.
  A step with the status not done gets no task.
- step content-change, one task per agent step (content_tasks): the items of STEP.json give the size (unit rows), and
  the check lists of the items give the level (list_level: 2 for LEVEL_2_LISTS, else 3). The task holds the key
  findings ([check, item] of each item). A task of level 3 whose items each belong to an unsolved task of the same
  step of an earlier iteration (unsolved_tasks) gets ESCALATED_LEVEL 4. A step without items gets the initial values of
  its prompt file. A task of task size 3 of a kind of BATCH_KINDS splits into tasks of SPLIT_ITEMS items, task size 1,
  with the key items [first, last] (indexes of the items of STEP.json) (split_task). A new call of the step replaces
  only the tasks of the agent steps (CONTENT_STEP_TASK: content-change.STEP and content-change.STEP.K).
- the waiting step of kb/build.py after the build run (next_tasks): one task per review batch of step decision-review,
  size from its decisions, level from the reasons of its decisions (review_batch_level: 2 when each reason is the reason
  of a listed triage rule, else 3); one task per window, size from its pages, level from the prompt file; one task per
  recovery of step pdf-recovery (key recoveries), size from the pages of its window files, level from the prompt file.
  These tasks replace the task of the step.
- step builder-change, one task per selected finding (builder_task) with the key rounds (writer, reviewer, fixer): the
  initial values of BUILDER_CHANGE_INITIAL (level 3, size 1; the task has no prompt file), or ESCALATED_LEVEL 4 when an
  unsolved task of an earlier iteration of level 3 or higher worked on the same finding; size 1 until the patch exists,
  then from the changed lines of the patch (patch_size, finish_builder_tasks). Each commit of an applied change gets
  one task builder-change.K.commit of the kind commit, level 1, size 1.
An unsolved task (unsolved_tasks) is a task of an earlier iteration of level 3 or higher with a result of
UNSOLVED_RESULTS. A task with the result proposal gives no escalation: no code applied its change.
Each prompt file of skills/knowledge-curation/agents/ holds the line "Initial task difficulty level: N. Initial task
size: M." (prompt_task_values). Step report sets the result of each task without result from its output file
(finish_tasks: done, or no output without output file) and counts the agent calls as the rounds of each task with an
agent configuration and an origin other than code.
"""
import argparse
import ast
from collections import Counter
import contextlib
import contextvars
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time

import benchmark
import build
from checks import record_stop
import loop_custody
import loop_sandbox
import ontology
import passages
import paths
import project_catalog
import settings
from row_write import ERROR_COLUMN
import triage

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from harness import commit_service
from database import open_database

STEPS = ('start', 'measure', 'findings', 'select', 'builder-change', 'content-change', 'measure-after', 'close',
         'report')
# Steps whose output each step needs: a step gets the status not done when one of them failed or was not done.
STEP_NEEDS = {
    'start': (),
    'measure': ('start',),
    'findings': ('measure',),
    'select': ('findings',),
    'builder-change': ('select',),
    'content-change': ('select',),
    'measure-after': ('start',),
    'close': ('findings', 'measure-after'),
    'report': (),
}
# Code of each step: a function of the step context (step_context) that returns the outputs of the step as a dict.
STEP_FUNCTIONS = {}
ROUNDS = 3
MAX_ITERATIONS = 3
OUT_FOLDERS = ('tmp', '_local')

ENTRY_REQUIRED = ('kb', 'db', 'build_out', 'input', 'target')
ENTRY_OPTIONAL = ('held_out', 'generalization', 'target_name')
ITERATION_FILE_KEYS = ('iterations', 'round')
# Rounds (section "Rounds" of kb/IMPROVEMENT-LOOP.md): at most 9 targets per round, at most 3 rounds per launch, at
# most 20 row orders per block of the Latin square.
MAX_ROUND_TARGETS = 9
MAX_LAUNCH_ROUNDS = 3
ROW_TRIES = 20
TARGET_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
ROUND_FILE_REQUIRED = ('seed', 'launch', 'rounds', 'targets')
ROUND_FILE_OPTIONAL = ('probes', 'tolerance')
ROUNDS_FILE = 'rounds.jsonl'
ROUND_FILE = 'round.json'
PROGRESS_FILE = 'progress.jsonl'
ROUND_REPORT_FILE = 'report.json'
ROUND_REPORT_TEXT = 'report.md'
INPUT_KINDS = {
    'sources': (('ids',), ()),
    'pages': (('id', 'pages'), ()),
    'terms': (('forms',), ()),
    'open_work': (('checks',), ('items',)),
    'questions': (('ids',), ()),
}
TARGET_KINDS = {
    'domain': (('domain_id',), ()),
    'checks': (('names',), ()),
    'questions': (('ids',), ()),
    'files': (('paths',), ()),
}
RUN_CONFIG_KEYS = ('difficulty_levels', 'agents_per_step', 'findings_per_iteration')
RUN_CONFIG_OPTIONAL = ('iteration_tests', 'time_limits', 'max_suspects')
# The processes that take a time limit of the key time_limits of the run configuration, in seconds. No value: no limit.
LIMITED_PROCESSES = ('suite', 'trial', 'build', 'benchmark')
RUNNING_FILE = 'running.json'
LOCK_FILE = 'improve.lock'
ITERATION_TESTS = ('suite', 'kb')
DIFFICULTY_LEVELS = ('1', '2', '3', '4')
CHECK_NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$')
CQ_ID = re.compile(r'^\|\s*(CQ-[\w-]+)\s*\|', re.M)
STATUSES = ('done', 'failed', 'not done')


class Refusal(Exception):
    """A refused option, key or identifier. messages: the list of the refusal texts."""

    def __init__(self, messages):
        self.messages = list(messages)
        super().__init__('; '.join(self.messages))


class AgentsPending(Exception):
    """A step that waits for the files of its agents. files: the paths of the missing files. The run stops with the
    exit code 3, and a later call resumes at the step."""

    def __init__(self, files):
        self.files = [str(path) for path in files]
        super().__init__(', '.join(self.files))


def now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path, what):
    """The JSON value of the file path. Refusal when the file is absent or holds no JSON."""
    path = Path(path)
    if not path.is_file():
        raise Refusal([f'{what} {path}: no file'])
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as error:
        raise Refusal([f'{what} {path}: no JSON ({error})']) from None


def repo_path(root, value):
    """The path of a value of the iteration file: an absolute path stays, a leading `~` gives the home folder, and a relative
    path starts at root."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path(root) / path


def read_stored(path):
    """The JSON value of a file that a stored record names. paths.portable wrote this name, so paths.local gives the file."""
    return json.loads(paths.local(path).read_text(encoding='utf-8'))


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True)


def file_mode(path):
    """The Git file mode of path: a link, a file that its owner can execute, or another file."""
    mode = os.lstat(path).st_mode
    return b'120000' if stat.S_ISLNK(mode) else b'100755' if mode & stat.S_IXUSR else b'100644'


def tree_fingerprint(root, skip_suffixes=()):
    """The content fingerprint of the working tree of root (module text, "Reuse of measures"): the SHA-256 of the
    sorted lines "PATH MODE HASH" of each tracked file and of each untracked file that Git does not ignore, with the content
    of the working tree, without the files with a suffix of skip_suffixes. A removed file gives no line, so a commit
    of the removal keeps the value. None without Git."""
    def run_git(*args, data=None):
        result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, input=data)
        if result.returncode != 0:
            raise OSError(result.stderr.decode('utf-8', 'replace').strip())
        return result.stdout

    try:
        listed = run_git('ls-files', '-s', '-z')
        status = run_git('--no-optional-locks', 'status', '--porcelain', '-z', '--untracked-files=all')
    except OSError:
        return None
    hashes = {}
    for record in listed.split(b'\0'):
        if record:
            meta, _, path = record.partition(b'\t')
            hashes[path] = meta.split()[0] + b' ' + meta.split()[1]
    changed, tokens = [], iter(status.split(b'\0'))
    for token in tokens:
        if len(token) < 4:
            continue
        code, path = token[:2], token[3:]
        if b'R' in code or b'C' in code:
            next(tokens, None)  # the source path of a rename or a copy
        full = Path(root) / os.fsdecode(path)
        if os.path.lexists(full) and not full.is_dir():
            changed.append(path)
        elif not os.path.lexists(full):
            hashes.pop(path, None)
    if changed:
        try:
            out = run_git('hash-object', '--stdin-paths', data=b'\n'.join(changed) + b'\n')
        except OSError:
            return None
        values = out.split()
        if len(values) != len(changed):
            return None
        hashes.update({path: file_mode(Path(root) / os.fsdecode(path)) + b' ' + value
                       for path, value in zip(changed, values)})
    suffixes = tuple(suffix.encode('utf-8') for suffix in skip_suffixes)
    lines = sorted(path + b' ' + value for path, value in hashes.items() if not (suffixes and path.endswith(suffixes)))
    return hashlib.sha256(b'\n'.join(lines)).hexdigest()


def out_dir(root, value):
    """The output folder DIR as an absolute path. Refusal when DIR lies outside tmp/ and _local/ of root or when Git
    does not ignore DIR (git check-ignore)."""
    root = Path(root).resolve()
    path = repo_path(root, value).resolve()
    try:
        relative = path.relative_to(root)
    except ValueError:
        raise Refusal([f'--out {value}: the folder lies outside the repository {root}']) from None
    if not relative.parts or relative.parts[0] not in OUT_FOLDERS or len(relative.parts) < 2:
        raise Refusal([f'--out {value}: the folder lies outside tmp/ and _local/ of the repository'])
    try:
        result = git(root, 'check-ignore', '-q', '--', str(relative))
    except OSError as error:
        raise Refusal([f'--out {value}: git check-ignore failed ({error})']) from None
    if result.returncode != 0:
        raise Refusal([f'--out {value}: Git does not ignore the folder (git check-ignore)'])
    return path


def apply_changes_value(option, env):
    """apply_changes: true with the option --apply-changes, else the key APPLY_CHANGES of env (true or false), else
    false (settings.flag). Refusal for another value of the key."""
    try:
        return settings.flag(settings.APPLY_CHANGES, option, env)
    except ValueError as error:
        raise Refusal([str(error)]) from None


def positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def text_list(value):
    return isinstance(value, list) and bool(value) and all(isinstance(item, str) and item for item in value)


def check_run_config(config):
    """The refusal texts of the run configuration: the keys difficulty_levels (object with keys 1 to 4, each value a
    non-empty JSON object), agents_per_step (object with a step of STEPS as key and a positive integer as value) and
    findings_per_iteration (positive integer). Each key is required. The optional key iteration_tests takes a value of
    ITERATION_TESTS. The optional key time_limits holds an object: a name of LIMITED_PROCESSES as key and a positive
    number of seconds as value. The optional key max_suspects takes a positive integer or null (suspect_commits). Another
    key is refused."""
    if not isinstance(config, dict):
        return ['run configuration: no JSON object']
    errors = [f'run configuration: key {key} unknown' for key in config
              if key not in RUN_CONFIG_KEYS + RUN_CONFIG_OPTIONAL]
    errors += [f'run configuration: key {key} missing' for key in RUN_CONFIG_KEYS if key not in config]
    levels = config.get('difficulty_levels')
    if 'difficulty_levels' in config:
        if not isinstance(levels, dict) or not levels:
            errors.append('run configuration: difficulty_levels is no non-empty JSON object')
        else:
            for level, agent in levels.items():
                if level not in DIFFICULTY_LEVELS:
                    errors.append(f'run configuration: difficulty_levels key {level} is no task difficulty level 1 to 4')
                elif not isinstance(agent, dict) or not agent:
                    errors.append(f'run configuration: difficulty_levels {level} is no non-empty JSON object')
    agents = config.get('agents_per_step')
    if 'agents_per_step' in config:
        if not isinstance(agents, dict) or not agents:
            errors.append('run configuration: agents_per_step is no non-empty JSON object')
        else:
            for step, count in agents.items():
                if step not in STEPS:
                    errors.append(f'run configuration: agents_per_step key {step} is no step')
                elif not positive_int(count):
                    errors.append(f'run configuration: agents_per_step {step} is no positive integer')
    if 'findings_per_iteration' in config and not positive_int(config['findings_per_iteration']):
        errors.append('run configuration: findings_per_iteration is no positive integer')
    if 'iteration_tests' in config and config['iteration_tests'] not in ITERATION_TESTS:
        errors.append(f'run configuration: iteration_tests is no value of {", ".join(ITERATION_TESTS)}')
    if config.get('max_suspects') is not None and not positive_int(config['max_suspects']):
        errors.append('run configuration: max_suspects is no positive integer and no null')
    limits = config.get('time_limits', {})
    if not isinstance(limits, dict):
        errors.append('run configuration: time_limits is no JSON object')
    else:
        for name, value in limits.items():
            if name not in LIMITED_PROCESSES:
                errors.append(f'run configuration: time_limits key {name} is no name of {", ".join(LIMITED_PROCESSES)}')
            elif isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
                errors.append(f'run configuration: time_limits {name} is no positive number of seconds')
    return errors


def json_text(text, path, what):
    """The JSON value of the text of the file path. Refusal with the path and the line when the text holds no JSON."""
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise Refusal([f'{what} {path}:{error.lineno}: no JSON ({error.msg})']) from None


def env_pairs(path, root=None):
    """The pairs of the file .env path (settings.read_env); with path None, the pairs of .env and .env.local of root, and a
    value of .env.local wins. Refusal for a line with no pair."""
    try:
        if path is None and root is not None and Path(root) != ROOT:
            return {**settings.read_env(Path(root) / '.env'), **settings.read_env(Path(root) / '.env.local')}
        return settings.read_env(path)
    except ValueError as error:
        raise Refusal([f'.env {error}']) from None


def source_ids(kb):
    """The source identifiers of the file sources.jsonl of the knowledge base folder kb. Refusal for a line with no
    JSON."""
    path = Path(kb) / 'sources.jsonl'
    if not path.is_file():
        return set()
    ids = set()
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if line.strip():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as error:
                raise Refusal([f'sources file {path}:{number}: no JSON ({error.msg})']) from None
            if isinstance(entry, dict) and entry.get('id'):
                ids.add(entry['id'])
    return ids


def question_ids(kb, root):
    """The competency question identifiers of the questions file of the key cq.questions of the checks.json of the
    knowledge base folder kb (a relative path starts at root). Refusal when checks.json holds no JSON object."""
    checks = Path(kb) / 'checks.json'
    if not checks.is_file():
        return set()
    value = json_text(checks.read_text(encoding='utf-8'), checks, 'checks file')
    if not isinstance(value, dict):
        raise Refusal([f'checks file {checks}: no JSON object'])
    cq = value.get('cq')
    if not isinstance(cq, dict) or not isinstance(cq.get('questions'), str):
        return set()
    questions = repo_path(root, cq['questions'])
    if not questions.is_file():
        return set()
    return set(CQ_ID.findall(questions.read_text(encoding='utf-8')))


def domain_ids(db):
    """The domain identifiers of the knowledge base: the rows of kb_domain of the database db. The command opens the
    database read-only. Refusal when the database holds no table kb_domain."""
    if not Path(db).is_file():
        return set()
    try:
        with contextlib.closing(open_database(Path(db).resolve(), 'ro')) as con:
            return {row[0] for row in con.execute('SELECT domain_id FROM kb_domain')}
    except sqlite3.Error as error:
        raise Refusal([f'database {db}: no readable table kb_domain ({error})']) from None


def tracked(root, value):
    """True when Git tracks the path value of the repository root (a file or a folder with a tracked file)."""
    path = Path(value)
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(Path(root).resolve())
        except ValueError:
            return False
    result = git(root, 'ls-files', '--', str(path))
    return result.returncode == 0 and bool(result.stdout.strip())


def check_kind_entry(where, entry, kinds):
    """The refusal texts of the shape of one entry of input or target: the key kind, its required keys and no other
    key."""
    if not isinstance(entry, dict):
        return [f'{where}: no JSON object']
    kind = entry.get('kind')
    if kind not in kinds:
        return [f'{where}: kind {kind} unknown']
    required, optional = kinds[kind]
    errors = [f'{where}: key {key} unknown' for key in entry if key not in ('kind', *required, *optional)]
    errors += [f'{where}: key {key} missing' for key in required if key not in entry]
    return errors


def page_item(value):
    if positive_int(value):
        return True
    return (isinstance(value, list) and len(value) == 2 and all(positive_int(item) for item in value)
            and value[0] <= value[1])


def check_input(where, entries, kb, root):
    """The refusal texts of the key input of one iteration entry."""
    if not isinstance(entries, list) or not entries:
        return [f'{where}: no non-empty list']
    errors, sources, questions = [], None, None
    for index, entry in enumerate(entries):
        at = f'{where}[{index}]'
        shape = check_kind_entry(at, entry, INPUT_KINDS)
        if shape:
            errors += shape
            continue
        kind = entry['kind']
        if kind in ('sources', 'pages') and sources is None:
            try:
                sources = source_ids(kb)
            except Refusal as refusal:
                return errors + refusal.messages
        if kind == 'sources':
            if not text_list(entry['ids']):
                errors.append(f'{at}: ids is no non-empty list of texts')
            else:
                errors += [f'{at}: source {key} not in {Path(kb) / "sources.jsonl"}' for key in entry['ids']
                           if key not in sources]
        elif kind == 'pages':
            if not isinstance(entry['id'], str) or not entry['id']:
                errors.append(f'{at}: id is no text')
            elif entry['id'] not in sources:
                errors.append(f'{at}: source {entry["id"]} not in {Path(kb) / "sources.jsonl"}')
            if not isinstance(entry['pages'], list) or not entry['pages'] or not all(
                    page_item(item) for item in entry['pages']):
                errors.append(f'{at}: pages is no non-empty list of page numbers or ranges [first, last]')
        elif kind == 'terms':
            if not text_list(entry['forms']):
                errors.append(f'{at}: forms is no non-empty list of texts')
        elif kind == 'open_work':
            if not text_list(entry['checks']):
                errors.append(f'{at}: checks is no non-empty list of texts')
            else:
                errors += [f'{at}: check {name} is no check name SECTION.NAME' for name in entry['checks']
                           if not CHECK_NAME.match(name)]
            if 'items' in entry and (not isinstance(entry['items'], list) or not entry['items']):
                errors.append(f'{at}: items is no non-empty list')
        elif kind == 'questions':
            if questions is None:
                try:
                    questions = question_ids(kb, root)
                except Refusal as refusal:
                    return errors + refusal.messages
            errors += check_questions(at, entry['ids'], questions)
    return errors


def check_questions(at, ids, questions):
    if not text_list(ids):
        return [f'{at}: ids is no non-empty list of texts']
    return [f'{at}: competency question {key} not in the questions file of the knowledge base' for key in ids
            if key not in questions]


def check_target(where, entries, kb, db, root):
    """The refusal texts of the key target of one iteration entry."""
    if not isinstance(entries, list) or not entries:
        return [f'{where}: no non-empty list']
    try:
        return target_errors(where, entries, kb, db, root)
    except Refusal as refusal:
        return refusal.messages


def target_errors(where, entries, kb, db, root):
    errors = []
    for index, entry in enumerate(entries):
        at = f'{where}[{index}]'
        shape = check_kind_entry(at, entry, TARGET_KINDS)
        if shape:
            errors += shape
            continue
        kind = entry['kind']
        if kind == 'domain':
            if not isinstance(entry['domain_id'], str) or not entry['domain_id']:
                errors.append(f'{at}: domain_id is no text')
            elif entry['domain_id'] not in domain_ids(db):
                errors.append(f'{at}: domain {entry["domain_id"]} is no kb_domain row of the knowledge base')
        elif kind == 'checks':
            if not text_list(entry['names']):
                errors.append(f'{at}: names is no non-empty list of texts')
            else:
                errors += [f'{at}: check {name} is no check name SECTION.NAME' for name in entry['names']
                           if not CHECK_NAME.match(name)]
        elif kind == 'questions':
            errors += check_questions(at, entry['ids'], question_ids(kb, root))
        elif kind == 'files':
            if not text_list(entry['paths']):
                errors.append(f'{at}: paths is no non-empty list of texts')
            else:
                errors += [f'{at}: path {path} is no tracked path' for path in entry['paths']
                           if not tracked(root, path)]
    return errors


def check_generalization(where, value, root):
    if not isinstance(value, dict):
        return [f'{where}: no JSON object']
    errors = [f'{where}: key {key} unknown' for key in value if key not in ('targets', 'out')]
    errors += [f'{where}: key {key} missing' for key in ('targets', 'out') if key not in value]
    if 'targets' in value:
        if not text_list(value['targets']):
            errors.append(f'{where}: targets is no non-empty list of texts')
        else:
            errors += [f'{where}: target {path} is no file' for path in value['targets']
                       if not repo_path(root, path).is_file()]
    if 'out' in value:
        out = value['out']
        if not isinstance(out, str) or not out or Path(out).is_absolute() or '..' in Path(out).parts:
            errors.append(f'{where}: out is no relative folder under DIR')
    return errors


def check_round_key(value, root):
    """The refusal texts of the key round of the iteration file: a JSON object with the only key dir, a folder RDIR
    that passes out_dir."""
    if not isinstance(value, dict):
        return ['iteration file: round is no JSON object']
    errors = [f'iteration file: round: key {key} unknown' for key in value if key != 'dir']
    if 'dir' not in value:
        return errors + ['iteration file: round: key dir missing']
    if not isinstance(value['dir'], str) or not value['dir']:
        return errors + ['iteration file: round: dir is no path text']
    try:
        out_dir(root, value['dir'])
    except Refusal as refusal:
        errors += [f'iteration file: round: {message}' for message in refusal.messages]
    return errors


def held_out_errors(at, value, root):
    """The refusal text of a held-out file that Git does not ignore (git check-ignore). A repository without Git, or a
    root outside a Git repository, gets no refusal."""
    try:
        result = git(root, 'check-ignore', '-q', '--', str(repo_path(root, value)))
    except OSError:
        return []
    if result.returncode == 1:
        return [f'{at}: held_out {value}: Git does not ignore the file; a held-out file lies in a folder that Git '
                f'ignores']
    return []


def check_iteration_file(data, root):
    """The refusal texts of the iteration file: the key iterations, a list of 1 to MAX_ITERATIONS entries, each with
    the keys of ENTRY_REQUIRED and ENTRY_OPTIONAL only, and the identifiers of each input and target in the knowledge
    base folder. The optional key round (check_round_key) asks for 1 entry with the key target_name and without the
    key generalization. A refusal text names no target name other than the target name of the entry."""
    if not isinstance(data, dict):
        return ['iteration file: no JSON object']
    errors = [f'iteration file: key {key} unknown' for key in data if key not in ITERATION_FILE_KEYS]
    if 'round' in data:
        errors += check_round_key(data['round'], root)
    entries = data.get('iterations')
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ITERATIONS:
        return errors + [f'iteration file: iterations is no list of 1 to {MAX_ITERATIONS} entries']
    if 'round' in data and len(entries) != 1:
        errors.append('iteration file: an iteration file with the key round holds 1 entry')
    for index, entry in enumerate(entries):
        at = f'iterations[{index}]'
        if not isinstance(entry, dict):
            errors.append(f'{at}: no JSON object')
            continue
        errors += [f'{at}: key {key} unknown' for key in entry if key not in (*ENTRY_REQUIRED, *ENTRY_OPTIONAL)]
        missing = [key for key in ENTRY_REQUIRED if key not in entry]
        errors += [f'{at}: key {key} missing' for key in missing]
        if 'target_name' in entry and (not isinstance(entry['target_name'], str)
                                       or not TARGET_NAME.match(entry['target_name'])):
            errors.append(f'{at}: target_name is no target name ({TARGET_NAME.pattern})')
        if 'round' in data:
            if 'target_name' not in entry:
                errors.append(f'{at}: key target_name missing: the iteration file holds the key round')
            if 'generalization' in entry:
                errors.append(f'{at}: key generalization with the key round: an iteration of a round takes no '
                              f'generalization check')
        for key in ('kb', 'db', 'build_out', 'held_out'):
            if key in entry and (not isinstance(entry[key], str) or not entry[key]):
                errors.append(f'{at}: {key} is no path text')
        if any(key in missing or not isinstance(entry[key], str) or not entry[key] for key in ('kb', 'db')):
            continue
        kb, db = repo_path(root, entry['kb']), repo_path(root, entry['db'])
        if not kb.is_dir():
            errors.append(f'{at}: kb {entry["kb"]} is no folder')
            continue
        if not db.is_file():
            errors.append(f'{at}: db {entry["db"]} is no file')
        if isinstance(entry.get('held_out'), str) and entry['held_out']:
            if not repo_path(root, entry['held_out']).is_file():
                errors.append(f'{at}: held_out {entry["held_out"]} is no file')
            else:
                errors += held_out_errors(at, entry['held_out'], root)
        if 'generalization' in entry:
            errors += check_generalization(f'{at}.generalization', entry['generalization'], root)
        if 'input' in entry:
            errors += check_input(f'{at}.input', entry['input'], kb, root)
        if 'target' in entry:
            errors += check_target(f'{at}.target', entry['target'], kb, db, root)
    return errors


def max_counts(iteration_count, config):
    """The maximum agent count and the round count of a run of iteration_count iterations."""
    per_round = sum(config['agents_per_step'].values())
    return dict(agents=iteration_count * per_round * ROUNDS, rounds=ROUNDS, iterations=iteration_count,
                agents_per_round=per_round)


def options_record(iteration, run_config, apply_changes):
    return dict(iteration=paths.stored(Path(iteration).resolve()), iteration_sha256=sha256(iteration),
                run_config=paths.stored(Path(run_config).resolve()), run_config_sha256=sha256(run_config),
                apply_changes=apply_changes)


def write_json(path, value):
    path = paths.local(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    part.write_text(paths.dumps(value, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(part, path)


@contextlib.contextmanager
def only_call(folder):
    """One command at a time writes folder. A second one gets a refusal and changes nothing. The system ends the lock with its
    process, so a stopped command needs no repair."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / LOCK_FILE).open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refusal([f'--out {folder}: another command of kb/improve.py works in this folder; call the command again '
                           'after its end']) from None
        yield


def new_state(options, first_iteration, earlier_runs=()):
    return dict(options=options, first_iteration=first_iteration, iteration=first_iteration, finished=[],
                complete=False, earlier_runs=list(earlier_runs))


def load_state(out, options):
    """The state of the run: the state of DIR/state.json for the same options, else a new state. Refusal for other
    options and an unfinished earlier run, and for a state file with no JSON or without the keys of new_state."""
    path = Path(out) / 'state.json'
    if not path.is_file():
        return new_state(options, 1)
    state = json_text(path.read_text(encoding='utf-8'), path, 'state file')
    if not isinstance(state, dict) or not isinstance(state.get('options'), dict) or not isinstance(
            state.get('first_iteration'), int) or not isinstance(state.get('finished'), list):
        raise Refusal([f'state file {path}: no JSON object with the keys options, first_iteration and finished'])
    # A state of an earlier version holds absolute paths: paths.portable makes them comparable.
    if paths.portable(state['options']) == options:
        state['options'] = options
        return state
    if not state.get('complete'):
        raise Refusal([f'{path}: an unfinished run with other options holds DIR; call the command with its options'])
    return next_state(state, options)


def next_state(state, options):
    """A new state after the complete state of an earlier run: the first iteration after the last iteration of the
    earlier run, and the earlier run in the key earlier_runs."""
    last = state['first_iteration'] + state['run_iterations'] - 1
    earlier = state.get('earlier_runs', []) + [dict(options=state['options'], first_iteration=state['first_iteration'],
                                                    last_iteration=last, finished=state['finished'])]
    return new_state(options, last + 1, earlier)


def finished_steps(state, iteration):
    return {record['step']: record for record in state['finished'] if record['iteration'] == iteration}


def append_review(path, title, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(f'\n### {title}\n\n{text}\n')


def target_name_of(entry):
    """The target name of an iteration entry: the key target_name, else the folder name of the knowledge base, ':' and
    the first 12 characters of the SHA-256 of the canonical JSON of the key target."""
    if entry.get('target_name'):
        return entry['target_name']
    text = json.dumps(entry['target'], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return f'{Path(entry["kb"]).name}:{hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]}'


def step_context(root, out, state, entry, config, iteration, step, done, round_info=None):
    """The context of one step. round_info: null, or the round of an iteration of a round (round, seed, position,
    positions, rdir: the folder of the store of the measures); it holds no order."""
    folder = Path(out) / f'iteration-{iteration}' / step
    return dict(root=Path(root), out=Path(out), iteration=iteration, entry=entry, run_config=config,
                kb_name=Path(entry['kb']).name, apply_changes=state['options']['apply_changes'], step=step,
                folder=folder, outputs={name: record['outputs'] for name, record in done.items()},
                target_name=target_name_of(entry), round=round_info)


class ProcessLimit(Exception):
    """A process that run_child stopped at its time limit."""


class CodeError(Exception):
    """An error of a function that ran in a child process; the text holds the name of its exception."""


# The folder of running.json, the time limits, the step and the sandbox of the running command (child_context, run_child,
# run_tests). sandbox false: a person gave the option --no-sandbox.
CHILD_CONTEXT = contextvars.ContextVar('child_context', default=dict(folder=None, limits={}, step=None,
                                                                             sandbox=True))


@contextlib.contextmanager
def child_context(**values):
    """Set values (folder, limits, step, sandbox) for the calls of run_child in the block."""
    token = CHILD_CONTEXT.set(dict(CHILD_CONTEXT.get(), **values))
    try:
        yield
    finally:
        CHILD_CONTEXT.reset(token)


def process_alive(pid):
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError, TypeError):
        return False
    return True


def report_running(folder):
    """Print the process that FOLDER/running.json names: the file stays when the command that waited for the process
    stopped before its end. A record of a process that no longer lives moves to running-interrupted.json."""
    path = Path(folder) / RUNNING_FILE
    record = stored_value(path)
    if record is None:
        return None
    text = (f'step {record.get("step")}, process ID {record.get("pid")}, start {record.get("start")}, output '
            f'{record.get("output")}, command {record.get("command")}')
    if process_alive(record.get('pid')):
        print(f'{path} names a process whose ID still lives: {text}', file=sys.stderr)
        return record
    record['interrupted'] = True
    write_json(path.with_name('running-interrupted.json'), record)
    path.unlink()
    print(f'an earlier call stopped before the end of its process: {text}', file=sys.stderr)
    return record


@contextlib.contextmanager
def running_record(command, pid, kind, output):
    """The file running.json of the folder of child_context during the block."""
    context = CHILD_CONTEXT.get()
    running = Path(context['folder']) / RUNNING_FILE if context['folder'] else None
    if running is None:
        yield
        return
    running.parent.mkdir(parents=True, exist_ok=True)
    write_json(running, dict(command=[str(part) for part in command], pid=pid, start=now(), step=context['step'],
                             kind=kind, limit=context['limits'].get(kind), output=str(output) if output else None))
    try:
        yield
    finally:
        running.unlink(missing_ok=True)


def run_child(command, cwd=None, env=None, output=None, kind=None):
    """Run command and wait for its end. While the process runs, the file running.json of the folder of child_context
    holds the command, the process ID, the start time, the step and the output file, and the output goes to the file
    output (the standard output, then the error output, which goes to OUTPUT.stderr until the end). kind: the name of
    the time limit (LIMITED_PROCESSES); without a value in the run configuration the process has no limit. At the
    limit, the command stops the process group that it started, keeps the output and raises ProcessLimit. Result: the
    completed process with the texts stdout and stderr."""
    context = CHILD_CONTEXT.get()
    limit = context['limits'].get(kind)
    with tempfile.TemporaryDirectory() as temporary:
        out = Path(output) if output else Path(temporary) / 'stdout'
        out.parent.mkdir(parents=True, exist_ok=True)
        err = out.with_name(out.name + '.stderr')
        with out.open('wb') as stdout, err.open('wb') as stderr:
            # A process with a limit gets its own group, so the stop at the limit reaches its child processes. Without a
            # limit the process stays in the group of this command, and a stop of the group reaches both.
            process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=stdout,
                                       stderr=stderr, start_new_session=limit is not None)
            started = time.monotonic()
            limit_reached = False
            try:
                with running_record(command, process.pid, kind, out if output else None):
                    process.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                limit_reached = True
            finally:
                if process.poll() is None or limit_reached:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(process.pid, signal.SIGKILL) if limit is not None else process.kill()
                    process.wait()
        texts = [path.read_bytes().decode('utf-8', 'replace') for path in (out, err)]
        out.write_text(''.join(texts), encoding='utf-8')
        err.unlink()
    done = subprocess.CompletedProcess(command, process.returncode, *texts)
    done.seconds = round(time.monotonic() - started, 3)
    if limit_reached:
        raise ProcessLimit(f'the process reached its time limit of {limit} seconds (key time_limits.{kind} of the run '
                           f'configuration); output before the stop: {output or texts}; command: '
                           f'{shlex.join(str(part) for part in command)}')
    return done


def run(root, out, state, entries, config, steps=None, round_info=None):
    """Run the steps of each iteration from the first unfinished step. Write DIR/state.json after each step. Return 0
    when each step of each iteration is finished, else 3 (a step without code, or a step that waits for the files of
    its agents: AgentsPending). round_info: the round of an iteration of a round (step_context), else null."""
    steps = STEP_FUNCTIONS if steps is None else steps
    out = Path(out)
    state['run_iterations'] = len(entries)
    write_json(out / 'state.json', state)
    for index, entry in enumerate(entries):
        iteration = state['first_iteration'] + index
        state['iteration'] = iteration
        done = finished_steps(state, iteration)
        review = out / f'iteration-{iteration}' / 'to-review.md'
        for step in STEPS:
            if step in done:
                continue
            failed = [need for need in STEP_NEEDS[step] if done.get(need, {}).get('status') != 'done']
            if failed:
                record = dict(iteration=iteration, step=step, status='not done', outputs={},
                              reason=f'step {", ".join(failed)} not done or failed', at=now())
            elif step not in steps:
                state['stopped_at'] = dict(iteration=iteration, step=step)
                write_json(out / 'state.json', state)
                print(f'iteration {iteration}: step {step} has no code; the run stops before the step',
                      file=sys.stderr)
                return 3
            else:
                context = step_context(root, out, state, entry, config, iteration, step, done, round_info)
                context['folder'].mkdir(parents=True, exist_ok=True)
                started = now()
                try:
                    with child_context(folder=out, limits=config.get('time_limits') or {}, step=step):
                        outputs = steps[step](context) or {}
                    record = dict(iteration=iteration, step=step, status='done', outputs=outputs, at=now())
                except AgentsPending as pending:  # the step waits for the files of its agents
                    state['stopped_at'] = dict(iteration=iteration, step=step, waiting=pending.files)
                    write_json(out / 'state.json', state)
                    print(f'iteration {iteration}: step {step} waits for the files of its agents; the run stops before '
                          f'the end of the step: {", ".join(pending.files)}', file=sys.stderr)
                    return 3
                except Exception as error:  # a failure of one step stops no other step
                    append_review(review, f'Step {step}: failure',
                                  f'Iteration {iteration}, step `{step}`: {type(error).__name__}: {error}')
                    record = dict(iteration=iteration, step=step, status='failed', outputs={},
                                  reason=f'{type(error).__name__}: {error}', at=now())
                if step in CODE_STEPS:
                    write_code_task(out, iteration, step, record, started, config, review)
            state['finished'].append(record)
            state.pop('stopped_at', None)
            done[step] = record
            write_json(out / 'state.json', state)
    state['complete'] = True
    write_json(out / 'state.json', state)
    return 0


# Task difficulty levels of each task kind of the run (kb/IMPROVEMENT-LOOP.md, section "Task difficulty and task
# size"): the levels of the agents of a step of agents_per_step. builder-change: a code change, its review and its fix
# (3), a commit (1), a code change that a task of the level 3 of an earlier iteration did not solve (4). content-change:
# a triage by a listed rule (2), a review of a decision against a source text (3), items that a task of the level 3 of
# an earlier iteration did not solve (4).
TASK_KIND_LEVELS = {'builder-change': ('1', '3', '4'), 'content-change': ('2', '3', '4')}
# The steps of code: each writes one task of the level 1 (code_task). The steps of TASK_KIND_LEVELS write the tasks of
# their agents.
CODE_STEPS = tuple(step for step in STEPS if step not in TASK_KIND_LEVELS)
# The unit of an output key of a code step, when the key names no unit (code_task).
CODE_STEP_UNITS = {'findings': {'count': 'findings'}}
GENERIC_CHECKS = 'generic-checks.json'
KB_CHECKS = 'kb-checks.json'
UNAVAILABLE = 'unavailable'
# Lists of a defects file of the gate that hold no defect: definitions that a passage check skipped and questions with an
# accepted absence of a block, and the review lists of structure (names that start with review.).
NOT_DEFECT_LISTS = ('skipped_definitions', 'accepted_absence')
# The keys of a gate check that state a result without a complete check: the measures and the report show them.
GATE_INFORMATION = ('information', 'reason')
# The statuses of a finding that no iteration closed. A line of an earlier version holds open for not fixed.
OPEN_STATUSES = ('not fixed', 'open', 'reopened')
FAILED_TEST = re.compile(r'^(FAIL|ERROR): (\S+) \(([^)]*)\)', re.M)
RAN_TESTS = re.compile(r'^Ran (\d+) tests? in ', re.M)
TEST_COUNTS = re.compile(r'^(?:OK|FAILED) \(([^)]*)\)$', re.M)
# The page of a passage locator: the document item reference plus ' p.N' (kb/passages.py, function of the docling
# headings).
LOCATOR_PAGE = re.compile(r'\sp\.(\d+)$')


def review_file(context):
    return Path(context['out']) / f'iteration-{context["iteration"]}' / 'to-review.md'


def read_jsonl(path):
    """The JSON objects of the lines of the file path; an empty list when the file is absent."""
    path = Path(path)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def write_jsonl(path, records):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    part.write_text(''.join(paths.dumps(record, ensure_ascii=False, sort_keys=True) + '\n' for record in records),
                    encoding='utf-8')
    os.replace(part, path)


def code_task(step, outputs, status, started, end, config):
    """The task of the code step step (CODE_STEPS): level 1, size 1, the actual size from the counts of outputs (each
    integer value and the length of each list value, with the unit of CODE_STEP_UNITS), the agent of the entry 1 of
    difficulty_levels (null without entry; code runs the step), origin code, the result status (done or failed), the
    seconds from started to end."""
    units = CODE_STEP_UNITS.get(step, {})
    counts = {}
    for key, value in (outputs if isinstance(outputs, dict) else {}).items():
        if isinstance(value, list):
            counts[units.get(key, key)] = len(value)
        elif isinstance(value, int) and not isinstance(value, bool):
            counts[units.get(key, key)] = value
    return dict(task_id=step, kind=step, difficulty_level=1, task_size=1, actual_size=counts or None,
                agent=config['difficulty_levels'].get('1'), origin='code', result=status,
                seconds=seconds_between(started, end), started=started)


def write_code_task(out, iteration, step, record, started, config, review):
    """Write the task of the code step step (code_task) into DIR/iteration-N/tasks.jsonl. A failure writes into
    to-review.md and stops nothing."""
    path = Path(out) / f'iteration-{iteration}' / TASKS_FILE
    try:
        task = code_task(step, record['outputs'], record['status'], started, record['at'], config)
        record_tasks(path, [task], keep_started=False)
    except Exception as error:  # the task line is a record; the step stays finished
        append_review(review, f'Step {step}: task of the code step',
                      f'Iteration {iteration}, step `{step}`: {type(error).__name__}: {error}. File: `{path}`.')


def task_kind_errors(config):
    """The refusal texts of the run configuration for the task kinds of the run: each task difficulty level of
    TASK_KIND_LEVELS of each step of agents_per_step needs an entry of difficulty_levels."""
    levels = config['difficulty_levels']
    return [f'run configuration: difficulty_levels holds no entry {level} for the task kind {kind}'
            for kind in config['agents_per_step'] for level in TASK_KIND_LEVELS.get(kind, ()) if level not in levels]


def step_start(context):
    """Step start (module text): task kinds of the run configuration, frozen checks, tag iteration/KB-N, line of
    DIR/iterations.jsonl."""
    root, folder, entry, iteration = context['root'], context['folder'], context['entry'], context['iteration']
    errors = task_kind_errors(context['run_config'])
    if errors:
        raise ValueError('; '.join(errors))
    checks = {}
    generic = root / 'kb' / 'checks.json'
    # The project of a user has no generic checks of its own: the file of this program then gives them.
    for name, source in ((GENERIC_CHECKS, generic if generic.is_file() else ROOT / 'kb' / 'checks.json'),
                         (KB_CHECKS, repo_path(root, entry['kb']) / 'checks.json')):
        if not source.is_file():
            raise ValueError(f'no checks file {source}')
        shutil.copyfile(source, folder / name)
        checks[name] = dict(file=str(folder / name), source=str(source), sha256=sha256(folder / name))
    tag = f'iteration/{context["kb_name"]}-{iteration}'
    head = git(root, 'rev-parse', '--verify', '-q', 'HEAD^{commit}')
    commit = head.stdout.strip() if head.returncode == 0 else None
    if commit is None:
        append_review(review_file(context), 'Step start: no tag',
                      f'Iteration {iteration}: the repository {root} has no commit HEAD; the command created no tag '
                      f'`{tag}`.')
        tag = None
    else:
        existing = git(root, 'rev-parse', '--verify', '-q', f'refs/tags/{tag}^{{commit}}')
        if existing.returncode == 0:
            if existing.stdout.strip() != commit:
                raise ValueError(f'tag {tag} exists on commit {existing.stdout.strip()}; HEAD is commit {commit}')
        else:
            commit_service.create_tag(root, tag, commit)
    round_info = context.get('round') or {}
    line = dict(iteration=iteration, kb=entry['kb'], tag=tag, commit=commit, start=now(), end=None,
                input=json.dumps(entry['input'], ensure_ascii=False, sort_keys=True),
                target=json.dumps(entry['target'], ensure_ascii=False, sort_keys=True),
                target_name=context.get('target_name') or target_name_of(entry),
                round=round_info.get('round'), position=round_info.get('position'))
    path = Path(context['out']) / 'iterations.jsonl'
    lines = [record for record in read_jsonl(path) if record.get('iteration') != iteration] + [line]
    write_jsonl(path, sorted(lines, key=lambda record: record['iteration']))
    return dict(checks=checks, tag=tag, commit=commit, iterations=str(path), records=write_records_start(context))


def write_records_start(context):
    """The content digests of the records of the database of the key db at the start of the iteration
    (RecordIndex.record_digests) into DIR/iteration-N/start/records-start.json: dict(db, exists, digests). A database
    file that does not exist gives exists false and no digest. A file of an earlier call stays: no step before step
    start changes the database. Result: the path of the file."""
    path = Path(context['folder']) / RECORDS_START_FILE
    if path.is_file():
        return str(path)
    db = repo_path(context['root'], context['entry']['db'])
    digests = {}
    if db.is_file() and db.stat().st_size:
        index = RecordIndex(db)
        try:
            digests = index.record_digests()
        finally:
            index.close()
    write_json(path, dict(db=str(db), exists=db.is_file(), digests=digests))
    return str(path)


def tag_errors(root, out, state, entries):
    """The refusal texts of the tags iteration/KB-N of the iterations of the run without a finished step start: a
    tag on a commit other than HEAD belongs to an earlier run in another output folder. A repository without a commit
    gives no refusal (step start writes the cause into to-review.md)."""
    head = git(root, 'rev-parse', '--verify', '-q', 'HEAD^{commit}')
    if head.returncode != 0:
        return []
    commit, errors = head.stdout.strip(), []
    for index, entry in enumerate(entries):
        iteration = state['first_iteration'] + index
        if 'start' in finished_steps(state, iteration):
            continue
        tag = f'iteration/{Path(entry["kb"]).name}-{iteration}'
        existing = git(root, 'rev-parse', '--verify', '-q', f'refs/tags/{tag}^{{commit}}')
        if existing.returncode == 0 and existing.stdout.strip() != commit:
            errors.append(f'tag {tag} exists on commit {existing.stdout.strip()}; HEAD is commit {commit}: an earlier '
                          f'run in an output folder other than {out} holds iteration {iteration}; call the command '
                          f'with the --out DIR of that run')
    return errors


# The program of code_call: it loads kb/ontology.py from the folder code of the argument, runs the function call and
# prints its result as JSON. An error gives the exit code 1 and one line with the type and the text of the exception.
CODE_RUNNER = """
import contextlib, json, sys
from pathlib import Path
a = json.loads(sys.argv[1])
sys.path.insert(0, a['code'])
import ontology, passages
try:
    if a['call'] == 'gate':
        passages.CHECKS_FILE = Path(a['generic']).resolve()
        passages.use_checks(a['kb_checks'])
        ontology.gate(a['db'], Path(a['folder']), a['inputs'])
    else:
        with contextlib.closing(ontology.open_db(a['db'], 'read')) as db:
            ontology.use_as_of(db, a['as_of'])
            blocks = [[row['id'], row.get('status', 'NONE')] for row in ontology.competency(db, a['path'])]
        Path(a['output']).write_text(json.dumps(blocks), encoding='utf-8')
except Exception as error:
    sys.exit('CODE_ERROR ' + type(error).__name__ + ': ' + ' '.join(str(error).split()))
"""


def code_call(root, call, folder, **arguments):
    """Run one measure in a new process that loads the present code of root/kb (the folder of this file when root holds
    no kb/ontology.py), so a measure after a change shows the changed code. The output goes to folder/CALL.txt."""
    folder = Path(folder)
    code = Path(root) / 'kb' if (Path(root) / 'kb' / 'ontology.py').is_file() else Path(__file__).resolve().parent
    argument = json.dumps(dict(arguments, call=call, folder=str(folder), code=str(code)), default=str)
    output = folder / f'{call}.txt'
    done = run_child([sys.executable, '-B', '-c', CODE_RUNNER, argument], output=output)
    if done.returncode != 0:
        last = (done.stderr.strip().splitlines() or ['no error output'])[-1]
        raise CodeError(last.removeprefix('CODE_ERROR ') if last.startswith('CODE_ERROR ') else
                        f'the process of the measure {call} ended with the exit code {done.returncode}: {last} '
                        f'(output {output})')


def run_gate(root, db, folder, generic, kb_checks, inputs):
    """ontology.gate of the present code of root (code_call) on the database file db with the frozen checks: generic
    replaces kb/checks.json and kb_checks the checks.json of the knowledge base folder. The call writes
    folder/gate.json, gate.ttl and defects/. Result: the content of gate.json."""
    code_call(root, 'gate', folder, db=db, generic=paths.local(generic), kb_checks=paths.local(kb_checks), inputs=inputs)
    return read_json(Path(folder) / 'gate.json', 'gate result')


def gate_checks(result):
    """The checks of a gate result with a status or a defects file: (SECTION.NAME, value) for the sections source
    and derived, and oops.pitfalls. The section open_work holds open work and no defect, so it gives no check here."""
    for section in ('source', 'derived'):
        for name, value in (result.get(section) or {}).items():
            if isinstance(value, dict) and ('status' in value or 'defects_file' in value):
                yield f'{section}.{name}', value
    if isinstance(result.get('oops'), dict):
        yield 'oops.pitfalls', result['oops']


def defect_lists(path):
    """The defect lists of a defects file of the gate: list name to rows, without the lists of NOT_DEFECT_LISTS and
    the review lists."""
    lists = read_stored(path).get('lists') or {}
    return {name: rows for name, rows in lists.items()
            if name not in NOT_DEFECT_LISTS and not name.startswith('review.') and isinstance(rows, list)}


def gate_measures(result):
    """The measures of a gate result: for each check its status and the row count of each defect list; a check with
    the status ERROR gets defects unavailable."""
    checks = {}
    for check, value in gate_checks(result):
        if value.get('status') == 'ERROR' or not value.get('defects_file'):
            checks[check] = dict(status=value.get('status'), defects=UNAVAILABLE, error=value.get('error'),
                                 **{key: value[key] for key in GATE_INFORMATION if value.get(key)})
        else:
            checks[check] = dict(status=value.get('status'), defects_file=value['defects_file'],
                                 defects={name: len(rows) for name, rows in defect_lists(value['defects_file']).items()},
                                 **{key: value[key] for key in GATE_INFORMATION if value.get(key)})
            if 'consistent' in value:
                checks[check]['consistent'] = value['consistent']
                checks[check]['errors'] = [str(message) for message in value.get('errors') or []]
    competency_queries = {}
    for check in ('source.cq', 'derived.cq'):
        value = (result.get(check.split('.')[0]) or {}).get('cq') or {}
        if value.get('status') in (None, 'ERROR'):
            competency_queries[check] = UNAVAILABLE
        else:
            competency_queries[check] = dict(status=value['status'], level=value.get('level'),
                                             blocks=value.get('blocks'), by_status=value.get('by_status'),
                                             not_passed=(value.get('not_passed') or {}).get('count'),
                                             **{key: (value.get(key) or {}).get('count')
                                                for key in ('no_level', 'without_block') if value.get(key)},
                                             **{key: value[key] for key in GATE_INFORMATION if value.get(key)})
    derived = result.get('derived') or {}
    return dict(checks=checks, competency_queries=competency_queries, violates=derived.get('violates'),
                options=result.get('checks', {}).get('options'))


def frozen_checks(start):
    """The content of the frozen checks of step start: the generic copy, then the copy of the knowledge base folder
    (a key of the second replaces the same key of the first)."""
    content = {}
    for name in (GENERIC_CHECKS, KB_CHECKS):
        value = read_stored(start['checks'][name]['file'])
        if not isinstance(value, dict):
            raise ValueError(f'{start["checks"][name]["file"]}: no JSON object')
        content.update(value)
    return content


def held_out_measures(root, db, path, as_of, folder):
    """The blocks of the held-out competency question file path on the database db (read-only) with the present code of
    root (code_call), with the status of each block in folder/held-out.json. Result: the counts."""
    folder = Path(folder)
    blocks = folder / 'held-out-blocks.json'
    code_call(root, 'held-out', folder, db=db, path=path, as_of=as_of, output=blocks)
    statuses = json.loads(blocks.read_text(encoding='utf-8'))
    blocks.unlink()
    write_json(folder / 'held-out.json', dict(file=str(path), blocks=statuses))
    by_status = {}
    for _, status in statuses:
        by_status[status] = by_status.get(status, 0) + 1
    return dict(blocks=len(statuses), by_status=by_status,
                not_passed=sum(1 for _, status in statuses if status != 'PASS'))


def test_id(name, inner):
    """The test identifier of a line FAIL: NAME (INNER) of unittest: INNER, with NAME appended when INNER does not end
    with it."""
    return inner if inner.endswith(f'.{name}') or inner == name else f'{inner}.{name}'


MEASURE_CACHE = 'measure-cache'
START_TESTS = 'start-tests.txt'
START_TESTS_RECORD = 'start-tests.json'


# Test files whose results depend on the content of a knowledge base database: step gate measures the same competency
# queries and the same OOPS pitfalls, so the tests of the loop leave these files out (module text, "Reuse of
# measures"). The key of a stored test result then leaves out the database files (TESTS_SKIP_SUFFIXES).
DATABASE_TESTS = ('test_competency_queries.py', 'test_oops_pitfalls.py')
TESTS_SKIP_SUFFIXES = ('.sqlite3',)
# The runner of the tests of the loop: unittest discovery of START with the top folder TOP, without the test files of
# the names of the third argument (a comma-separated list), with the output of unittest.TextTestRunner and the outcome line
# of loop_sandbox.OUTCOME_RUNNER. The variable of the environment OUTCOME_TOKEN names its token; the runner removes the
# variable, so no process that a test starts takes the same token.
OUTCOME_TOKEN = 'LOOP_OUTCOME_TOKEN'
TOKEN_RUNNER = f'''
import os
token = os.environ.pop({OUTCOME_TOKEN!r}, 'outcomes')
{loop_sandbox.OUTCOME_RUNNER}'''
TEST_RUNNER = TOKEN_RUNNER + """
start, top, skip = sys.argv[1], sys.argv[2], set(sys.argv[3].split(','))
sys.path[:0] = [os.getcwd(), top]
def keep(suite):
    kept = unittest.TestSuite()
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            kept.addTest(keep(test))
            continue
        module = sys.modules.get(type(test).__module__)
        if os.path.basename(getattr(module, '__file__', '') or '') not in skip:
            kept.addTest(test)
    return kept
suite = keep(unittest.defaultTestLoader.discover(start, top_level_dir=top))
sys.exit(0 if Runner().run(suite).wasSuccessful() else 1)
"""


def test_command(scope, name=None):
    """The test command of the scope: suite, the tests of the folder tests; kb, the tests of the folder tests/NAME of
    the knowledge base (top folder tests). Both leave out the test files of DATABASE_TESTS."""
    start = 'tests' if scope != 'kb' else f'tests/{name}'
    return [sys.executable, '-B', '-c', TEST_RUNNER, start, 'tests', ','.join(DATABASE_TESTS)]


def tests_fingerprint(root):
    """The content fingerprint of the key of a stored test result: tree_fingerprint without the database files."""
    return tree_fingerprint(root, TESTS_SKIP_SUFFIXES)


def run_with_outcomes(command, cwd, output, env=None, kind='suite'):
    """Run the test command command, which prints the outcome line of TOKEN_RUNNER, and write its output without this
    line to the file output. Result: the completed process with the key outcomes (loop_sandbox.read_outcomes)."""
    token = loop_sandbox.outcome_token()
    result = run_child(command, cwd, dict(os.environ if env is None else env, **{OUTCOME_TOKEN: token}), output, kind)
    result.stderr, result.outcomes = loop_sandbox.read_outcomes(result.stderr, token)
    Path(output).write_text(result.stdout + result.stderr, encoding='utf-8')
    return result


# The counts of a test measure that state a defect, and the counts that a report shows. A measure of an earlier version
# holds no unexpected_successes.
FAILURE_COUNTS = ('failures', 'errors', 'unexpected_successes')
REPORTED_COUNTS = ('ran', *FAILURE_COUNTS, 'skipped')


def summary_counts(text):
    """The counts of the last line OK (...) or FAILED (...) of the unittest output text, by name."""
    found = TEST_COUNTS.findall(text)
    return {key: int(value) for key, value in re.findall(r'([a-z][a-z ]*)=(\d+)', found[-1])} if found else {}


def test_measures(root, output, command):
    """Run the test command command in the repository root and write its output to the file output. Result: ran,
    failures, errors, skipped, expected_failures, unexpected_successes, failed (a list of [kind, test identifier], kind
    failure, error or unexpected_success) and outcomes (test identifier to outcome, or null when the process gave no
    outcome line). ValueError when the output holds no line Ran N tests."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    result = run_with_outcomes(command, root, output)
    ran = RAN_TESTS.search(result.stderr)
    if ran is None:
        raise ValueError(f'the test suite gave no line "Ran N tests" (exit code {result.returncode}, output {output})')
    counts = summary_counts(result.stderr)
    failed = [['failure' if kind == 'FAIL' else 'error', test_id(name, inner)]
              for kind, name, inner in FAILED_TEST.findall(result.stderr)]
    failed += [['unexpected_success', name] for name, outcome in sorted((result.outcomes or {}).items())
               if outcome == 'unexpected_success']
    return dict(ran=int(ran.group(1)), failures=counts.get('failures', 0), errors=counts.get('errors', 0),
                skipped=counts.get('skipped', 0), expected_failures=counts.get('expected failures', 0),
                unexpected_successes=counts.get('unexpected successes', 0), failed=failed, outcomes=result.outcomes,
                returncode=result.returncode, output=str(output))


def store_key(*parts):
    return hashlib.sha256('\n'.join(str(part) for part in parts).encode('utf-8')).hexdigest()


def tests_key(fingerprint, scope, name=None):
    """The key of a stored result of the tests: the SHA-256 of the content fingerprint, of the scope (suite, or kb with
    the folder name of the knowledge base), of the Python version and of the platform."""
    return store_key('tests-2', fingerprint, scope if scope == 'suite' else f'{scope}:{name}', sys.version, sys.platform)


TREE_CHANGED = ('a file of the working tree changed while the measure ran; the measure can hold values of both '
                'contents, and the store holds no copy of it')


def tests_reusable(tests):
    """True for a test record without a failure, an error and an unexpected success. A failure can have a cause outside
    the key (a full disk), so the next measure runs the tests again."""
    return isinstance(tests, dict) and not any(tests.get(key) for key in FAILURE_COUNTS)


def measure_store(context):
    """The store of the measures: RDIR/measure-cache/ for an iteration of a round, else DIR/measure-cache/."""
    rdir = (context.get('round') or {}).get('rdir')
    return Path(rdir if rdir else context['out']) / MEASURE_CACHE


def touch(path):
    """Set the modification time of the stored file path to now: the cleanup of temporary files (cleanup_iteration)
    keeps a stored file that one of the last KEEP_ITERATIONS iterations used."""
    try:
        os.utime(path)
    except OSError:
        pass


def stored_value(path):
    """The JSON object of the stored file path, or None for an absent file or a file without a JSON object."""
    try:
        value = read_stored(path)
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def file_digest(path):
    """The SHA-256 of the file path, or the text absent for no path or a missing file."""
    path = paths.local(path) if path else None
    return sha256(path) if path and path.is_file() else 'absent'


def tests_result(root, output, store, scope, name):
    """The measure of the tests (module text, "Reuse of measures"). Result: (value, path of the stored file that the
    value reuses, or None)."""
    if scope == 'kb' and not (Path(root) / 'tests' / name).is_dir():
        return dict(ran=0, failures=0, errors=0, skipped=0, failed=[], outcomes={}, returncode=None, output=None, scope=scope,
                    note=f'no folder tests/{name}: the command ran no test'), None
    fingerprint = tests_fingerprint(root)
    path = None if fingerprint is None else Path(store) / f'tests-{tests_key(fingerprint, scope, name)}.json'
    stored = stored_value(path) if path else None
    if stored is not None and tests_reusable(stored.get('tests')):
        touch(path)
        return dict(stored['tests'], reused_from=str(path)), path
    value = dict(test_measures(root, output, test_command(scope, name)), scope=scope)
    if path is not None and tests_fingerprint(root) != fingerprint:
        value['not_stored'] = TREE_CHANGED
    elif path is not None:
        write_json(path, dict(fingerprint=fingerprint, scope=scope, kb=name if scope == 'kb' else None, tests=value,
                              at=now()))
    return value, None


def gate_key(root, db, start, build_out, inputs):
    """The key of a stored result of the gate (module text, "Reuse of measures"), or None without a fingerprint."""
    fingerprint = tree_fingerprint(root, ('.sqlite3',))
    if fingerprint is None:
        return None
    files = [db, start['checks'][GENERIC_CHECKS]['file'], start['checks'][KB_CHECKS]['file'],
             Path(build_out) / build.STATE_FILE, inputs['maps_index'],
             *(repo_path(root, inputs[key]) if inputs.get(key) else None for key in ('cq_file', 'cq_expect'))]
    return store_key('gate-2', fingerprint, *(file_digest(file) for file in files))


def gate_storable(gate):
    """True when no check of the gate measures gate has the status ERROR: a stored file keeps no failure of a cause
    outside the key, for example a lock of the database file (module text, "Reuse of measures")."""
    return not any(value.get('status') == 'ERROR' for value in (gate.get('checks') or {}).values())


def measure(context):
    """The measures of step measure and of step measure-after (module text) in the folder of the step."""
    root, folder, entry = context['root'], context['folder'], context['entry']
    start = context['outputs']['start']
    db, build_out = repo_path(root, entry['db']), repo_path(root, entry['build_out'])
    errors = {}
    measures = dict(iteration=context['iteration'], step=context['step'], db=str(db), build_out=str(build_out),
                    checks={name: record['sha256'] for name, record in start['checks'].items()}, errors=errors)

    def failed(key, error, file):
        """Record the failed measure key in errors and in DIR/iteration-N/to-review.md at the moment of the
        failure."""
        errors[key] = str(error) if isinstance(error, CodeError) else f'{type(error).__name__}: {error}'
        append_review(review_file(context), f'Step {context["step"]}: measure {key} unavailable',
                      f'Iteration {context["iteration"]}, step `{context["step"]}`: the measure `{key}` gets the value '
                      f'unavailable. Cause: {errors[key]}. File: `{file}`. Output: `{folder / "measures.json"}`.')

    state_file = build_out / build.STATE_FILE
    build_state = None
    try:
        build_state = json.loads(state_file.read_text(encoding='utf-8'))
        if not isinstance(build_state, dict):
            raise ValueError(f'{state_file}: no JSON object')
    except (OSError, ValueError) as error:
        build_state = None
        failed('build_state', error, state_file)
    inputs = dict(maps_index=str(build_out / build.load_sources.MAP_INDEX),
                  map_roots={build.load_sources.MAP_ROOT: str(build_out)},
                  **{key: str(paths.local(build_state[key])) if build_state and build_state.get(key) else None
                     for key in build.GATE_OPTIONS})
    measures['gate_inputs'] = inputs
    store = measure_store(context)
    reused = measures['reused'] = dict(tests=None, gate=None)
    measures['not_stored'] = {}
    seconds = measures['seconds'] = dict(gate=None, held_out=None, tests=None)
    clock = time.monotonic()
    try:
        key = gate_key(root, db, start, build_out, inputs)
        path = None if key is None else store / f'gate-{key}.json'
        stored = stored_value(path) if path else None
        if (stored is not None and isinstance(stored.get('gate'), dict) and stored.get('folder')
                and (paths.local(stored['folder']) / 'gate.json').is_file()):
            measures['gate'], measures['competency_queries'] = stored['gate'], stored['competency_queries']
            reused['gate'] = str(path)
            touch(path)
        else:
            gate = gate_measures(run_gate(root, db, folder, start['checks'][GENERIC_CHECKS]['file'],
                                          start['checks'][KB_CHECKS]['file'], inputs))
            key_after = gate_key(root, db, start, build_out, inputs)
            measures['gate'] = dict(file=str(folder / 'gate.json'), checks=gate['checks'], violates=gate['violates'],
                                    options=gate['options'])
            measures['competency_queries'] = gate['competency_queries']
            if path is not None and key_after != key:
                measures['not_stored']['gate'] = TREE_CHANGED
            elif path is not None and gate_storable(measures['gate']):
                write_json(path, dict(folder=str(folder), gate=measures['gate'],
                                      competency_queries=measures['competency_queries'], at=now()))
    except Exception as error:  # a measure that fails gets the value unavailable
        measures['gate'] = measures['competency_queries'] = UNAVAILABLE
        failed('gate', error, db)
    seconds['gate'] = round(time.monotonic() - clock, 3)
    if entry.get('held_out'):
        clock = time.monotonic()
        try:
            as_of = frozen_checks(start).get('as_of')
            if as_of is None:
                raise ValueError('the frozen checks hold no key as_of')
            measures['held_out'] = held_out_measures(root, db, repo_path(root, entry['held_out']), as_of, folder)
        except Exception as error:
            measures['held_out'] = UNAVAILABLE
            failed('held_out', error, repo_path(root, entry['held_out']))
        seconds['held_out'] = round(time.monotonic() - clock, 3)
    clock = time.monotonic()
    try:
        scope = (context.get('run_config') or {}).get('iteration_tests', 'suite')
        measures['tests'], path = tests_result(root, folder / 'tests.txt', store, scope, context.get('kb_name')
                                               or Path(entry['kb']).name)
        reused['tests'] = None if path is None else str(path)
        if measures['tests'].get('not_stored'):
            measures['not_stored']['tests'] = measures['tests']['not_stored']
    except Exception as error:
        measures['tests'] = UNAVAILABLE
        failed('tests', error, folder / 'tests.txt')
    seconds['tests'] = round(time.monotonic() - clock, 3)
    if build_state is None:
        measures['build_open_work'] = UNAVAILABLE
    else:
        entries = build_state.get('open_work') or []
        write_json(folder / 'open-work.json', dict(file=str(state_file), open_work=entries))
        measures['build_open_work'] = dict(count=len(entries), file=str(folder / 'open-work.json'))
    for key, cause in measures['not_stored'].items():
        append_review(review_file(context), f'Step {context["step"]}: measure {key} not stored',
                      f'Iteration {context["iteration"]}, step `{context["step"]}`: {cause}. '
                      f'File: `{folder / "measures.json"}`.')
    write_json(folder / 'measures.json', measures)
    return dict(measures=str(folder / 'measures.json'),
                unavailable=sorted(key for key in ('gate', 'competency_queries', 'held_out', 'tests', 'build_open_work')
                                   if measures.get(key) == UNAVAILABLE), reused=reused, seconds=seconds)


def step_measure(context):
    return measure(context)


def item_of(name, row):
    """The item key of a row of the list name (build.item_key): a text for a key of one cell, a list of texts for a
    key of several cells, the JSON text for a row that is a JSON object."""
    if isinstance(row, dict):
        return json.dumps(row, ensure_ascii=False, sort_keys=True)
    key = build.item_key(name, row) if isinstance(row, (list, tuple)) else [str(row)]
    return key[0] if len(key) == 1 else key


def finding_key(kb, check, item):
    return (kb, *pair_key(check, item))


# Keys of a finding line that an older line lacks, with the value of a line without the key (read_findings).
FINDING_LINE_DEFAULTS = (('targets', list), ('reopened_by', lambda: None), ('reopen_count', lambda: 0))
# The default count of commits of the key suspects of a reopened finding of another target (suspect_commits). The key
# max_suspects of the run configuration gives another count, or null for each commit.
MAX_SUSPECTS = 200


def read_findings(path):
    """The lines of DIR/findings.jsonl. A line without a key of FINDING_LINE_DEFAULTS gets its default value: targets
    [], reopened_by null, reopen_count 0."""
    lines = read_jsonl(path)
    for line in lines:
        for key, default in FINDING_LINE_DEFAULTS:
            line.setdefault(key, default())
    return lines


def add_target(line, name):
    """Add the target name name to the sorted list targets of the finding line line."""
    line['targets'] = sorted(set(line.get('targets') or []) | {name})


def reopen(line, iteration, step, name):
    """Give the closed finding line line the status reopened, the key reopened_by (iteration, step and target name of
    the iteration that reports the finding again) and the count reopen_count plus 1."""
    line.update(status='reopened', reopened_by=dict(iteration=iteration, step=step, target_name=name),
                reopen_count=(line.get('reopen_count') or 0) + 1)


def suspect_commits(root, out, closed_by, commit, limit=MAX_SUSPECTS):
    """The commits of git log C..S (hash and subject, newest first): C is the key commit of the line of
    DIR/iterations.jsonl of the iteration closed_by, S is commit. limit: the highest count of the list, None for each
    commit. Result: suspects (the list), suspects_total (the count of the range, None when a commit is absent or git log
    fails) and suspects_rest (the command that prints each commit when the list holds fewer, else None)."""
    unknown = dict(suspects=[], suspects_total=None, suspects_rest=None)
    start = next((line.get('commit') for line in read_jsonl(Path(out) / 'iterations.jsonl')
                  if line.get('iteration') == closed_by), None)
    if not start or not commit:
        return unknown
    span = f'{start}..{commit}'
    try:
        result = git(root, 'log', '--format=%H%x09%s', span)
    except OSError:
        return unknown
    if result.returncode != 0:
        return unknown
    found = [dict(commit=hash_, subject=subject) for hash_, _, subject in
             (text.partition('\t') for text in result.stdout.splitlines() if text.strip())]
    listed = found if limit is None else found[:limit]
    return dict(suspects=listed, suspects_total=len(found),
                suspects_rest=None if len(listed) == len(found) else f'git log --format="%H %s" {span}')


def collect_defects(folder, measures):
    """The findings of the measures of measures.json of folder: a dict from (check, item JSON) to dict(check, item,
    cause, measure, rows). Result: (findings, measured): measured lists the measures with a value."""
    found, measured = {}, []

    def add(check, item, cause, source, row):
        key = pair_key(check, item)
        found.setdefault(key, dict(check=check, item=item, cause=cause, measure=source, rows=[]))['rows'].append(row)

    gate = measures.get('gate')
    if isinstance(gate, dict):
        for check, value in gate['checks'].items():
            if value.get('defects') == UNAVAILABLE:
                continue
            measured.append(check)
            cause = 'unclassified' if check.endswith('.cq') else 'content'
            for name, rows in defect_lists(value['defects_file']).items():
                for row in rows:
                    add(f'{check}.{name}', item_of(name.rsplit('.', 1)[-1], row), cause, 'gate', row)
            if value.get('consistent') is False:  # derived.check_owl: one defect per inconsistency message
                for message in value.get('errors') or []:
                    add(f'{check}.errors', message, 'content', 'gate', [message])
    tests = measures.get('tests')
    if isinstance(tests, dict):
        measured.append('tests')
        for kind, name in tests['failed']:
            add(f'tests.{kind}', name, 'builder', 'tests', [name])
    open_work = measures.get('build_open_work')
    if isinstance(open_work, dict):
        measured.append('build_open_work')
        for entry in read_stored(open_work['file'])['open_work']:
            check = str(entry.get('check'))
            item = entry.get('item')
            item = [str(cell) for cell in item] if isinstance(item, list) else [str(item)]
            add(f'build.{check}', item[0] if len(item) == 1 else item, 'content', 'build_open_work',
                entry.get('row', entry.get('item')))
    return found, measured


def cells(value):
    """The texts of a row: each text of the row and of its nested lists and objects."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from cells(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from cells(item)


# Tables of the records of an item (closure_records) and the key column of each: step start stores the content digest
# of each row (RECORDS_START_FILE), step close compares the rows of an item with it. src_extraction_record: the
# extraction records of an edition (key edition_id).
RECORD_TABLES = (('kb_meaning', 'meaning_id'), ('kb_fact', 'fact_id'), ('kb_lexical_form', 'form_id'),
                 ('src_entity_occurrence', 'occurrence_id'), ('src_source_passage', 'passage_id'),
                 ('document_section', 'section_id'), ('document_edition', 'edition_id'),
                 ('source_document', 'document_id'), ('src_extraction_record', 'edition_id'))
# Tables of the records that a text of an item names (RecordIndex.text_record).
TEXT_RECORD_TABLES = RECORD_TABLES[2:8]
# Columns of the time of a row write (kb/row_write.py): no part of the content digest of a row.
ROW_TIME_COLUMNS = ('_created_at', '_last_updated_at')
# Content columns of a table whose digest takes only these columns (RecordIndex.digests). src_extraction_record: the
# step verify-extraction of kb/build.py writes extracted_on, verified_on, tool_version and span_count of each edition
# of manifest.json again on each run; only text_sha256 tells a change of the extracted text.
DIGEST_COLUMNS = {'src_extraction_record': ('text_sha256',)}
RECORDS_START_FILE = 'records-start.json'


# The cause of a finding on an imported entity (module text, step findings): no agent of the build fixes the content of
# a structured source, so step select and step content-change skip these findings.
IMPORTED_CAUSE = 'imported'
IMPORTED_SUBJECTS_SQL = """
WITH rdf_passage AS (
  SELECT p.passage_id FROM src_source_passage p
  JOIN document_section s ON s.section_id = p.section_id
  JOIN src_extraction_record x ON x.edition_id = s.edition_id
  WHERE x.arguments = ?),
subject_origin AS (
  SELECT subject,
         MAX(passage_id IN (SELECT passage_id FROM rdf_passage)) AS structured,
         MAX(passage_id IS NOT NULL AND passage_id NOT IN (SELECT passage_id FROM rdf_passage)) AS other
  FROM kb_fact WHERE origin = 'asserted' GROUP BY subject)
SELECT subject FROM subject_origin WHERE structured = 1 AND other = 0
  AND NOT EXISTS (SELECT 1 FROM kb_entity e JOIN kb_meaning m ON m.entity_id = e.entity_id
                  WHERE subject IN (e.iri, e.entity_id) AND m.passage_id IS NOT NULL
                    AND m.passage_id NOT IN (SELECT passage_id FROM rdf_passage))"""


def source_passage_range(source):
    """The first passage ID psg:SOURCE:* and the first text after the last one: ';' is the character after ':'.

    A comparison with both texts uses the key of the table. A function on the column reads each passage."""
    return f'psg:{source}:', f'psg:{source};'


class RecordIndex:
    """The records of the database db (read-only) that a text of a defect row names: the domains, the documents and
    the written forms of a meaning, an entity, a lexical form, an occurrence, a passage, a section, an edition or a
    document."""

    def __init__(self, db):
        self.con = open_database(Path(db).resolve(), 'ro')
        self.tables = {name for name, in self.con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.cache = {}

    def close(self):
        self.con.close()

    def imported_subjects(self):
        """The subjects of the imported entities (module text, step findings): each subject of an asserted fact whose
        asserted facts all cite a passage of a structured source (extraction record build.RDF_CUT), and whose
        entity has no meaning that cites another passage."""
        tables = ('kb_fact', 'kb_entity', 'kb_meaning', 'src_source_passage', 'document_section',
                  'src_extraction_record')
        return self.values(tables, IMPORTED_SUBJECTS_SQL, (build.RDF_CUT,))

    def values(self, tables, sql, args):
        if not set(tables) <= self.tables:
            return set()
        return {row[0] for row in self.con.execute(sql, args) if row[0] is not None}

    def rows(self, tables, sql, args):
        if not set(tables) <= self.tables:
            return []
        return list(self.con.execute(sql, args))

    def text_record(self, value):
        """The passages of the record that the text value names when value is the identifier of a lexical form, an
        occurrence, a passage, a section, an edition or a document: the passages of refs and the passages of the
        section, of the sections of the edition or of the sections of the editions of the document. None when value
        names no such record."""
        named = any(self.values(tables, sql, (value,)) for tables, sql in (
            (('kb_lexical_form',), 'SELECT form_id FROM kb_lexical_form WHERE form_id=?'),
            (('src_entity_occurrence',), 'SELECT occurrence_id FROM src_entity_occurrence WHERE occurrence_id=?'),
            (('src_source_passage',), 'SELECT passage_id FROM src_source_passage WHERE passage_id=?'),
            (('document_section',), 'SELECT section_id FROM document_section WHERE section_id=?'),
            (('document_edition',), 'SELECT edition_id FROM document_edition WHERE edition_id=?'),
            (('source_document',), 'SELECT document_id FROM source_document WHERE document_id=?')))
        if not named:
            return None
        passages_ = set(self.refs(value)['passages'])
        passages_ |= self.values(
            ('src_source_passage', 'document_section', 'document_edition'),
            'SELECT p.passage_id FROM src_source_passage p JOIN document_section s USING(section_id) JOIN '
            'document_edition e USING(edition_id) WHERE s.section_id=? OR e.edition_id=? OR e.document_id=?',
            (value, value, value))
        return passages_

    def passage_documents(self, passage):
        return self.values(('src_source_passage', 'document_section', 'document_edition'),
                           'SELECT e.document_id FROM src_source_passage p JOIN document_section s USING(section_id) '
                           'JOIN document_edition e USING(edition_id) WHERE p.passage_id=?', (passage,))

    def refs(self, value):
        """dict(domains, documents, passages, forms) of the text value: sets of domain identifiers, document
        identifiers, passage identifiers and written forms in lower case."""
        if value in self.cache:
            return self.cache[value]
        meanings = self.values(('kb_meaning',), 'SELECT meaning_id FROM kb_meaning WHERE meaning_id=? OR entity_id=?',
                               (value, value))
        forms = self.values(('kb_lexical_form',), 'SELECT form_id FROM kb_lexical_form WHERE form_id=?', (value,))
        passages_ = self.values(('src_source_passage',), 'SELECT passage_id FROM src_source_passage WHERE passage_id=?',
                                (value,))
        if 'src_entity_occurrence' in self.tables:
            for passage, form, meaning in self.con.execute(
                    'SELECT passage_id,form_id,meaning_id FROM src_entity_occurrence WHERE occurrence_id=?', (value,)):
                passages_.add(passage)
                forms.add(form)
                if meaning is not None:
                    meanings.add(meaning)
        for form in list(forms):
            meanings |= self.values(('kb_meaning_form',), 'SELECT meaning_id FROM kb_meaning_form WHERE form_id=?',
                                    (form,))
        domains = set()
        for meaning in meanings:
            domains |= self.values(('kb_meaning',), 'SELECT domain_id FROM kb_meaning WHERE meaning_id=?', (meaning,))
            passages_ |= self.values(('kb_meaning',), 'SELECT passage_id FROM kb_meaning WHERE meaning_id=?',
                                     (meaning,))
            forms |= self.values(('kb_meaning_form',), 'SELECT form_id FROM kb_meaning_form WHERE meaning_id=?',
                                 (meaning,))
        documents = set()
        for passage in passages_:
            documents |= self.passage_documents(passage)
        documents |= self.values(('document_section', 'document_edition'),
                                 'SELECT e.document_id FROM document_section s JOIN document_edition e '
                                 'USING(edition_id) WHERE s.section_id=?', (value,))
        documents |= self.values(('document_edition',), 'SELECT document_id FROM document_edition WHERE edition_id=?',
                                 (value,))
        documents |= self.values(('source_document',), 'SELECT document_id FROM source_document WHERE document_id=?',
                                 (value,))
        written = set()
        for form in forms:
            written |= {text.casefold() for text in self.values(
                ('kb_lexical_form',), 'SELECT written_form FROM kb_lexical_form WHERE form_id=?', (form,))}
        self.cache[value] = dict(domains=domains, documents=documents, passages=passages_, forms=written)
        return self.cache[value]

    def row_refs(self, rows):
        """The union of refs over the texts of rows, with texts: the texts of the rows in lower case."""
        out = dict(domains=set(), documents=set(), passages=set(), forms=set(), texts=set())
        for value in cells(rows):
            out['texts'].add(value.casefold())
            for key, found in self.refs(value).items():
                out[key] |= found
        return out

    def digests(self, table, column, key=None):
        """The content digests of the rows of table: dict 'TABLE:KEY' to the SHA-256 of the rows with the value KEY of
        the column column, without the columns of ROW_TIME_COLUMNS. A table of DIGEST_COLUMNS: only the columns of
        DIGEST_COLUMNS. key: one value of column, else each value."""
        if table not in self.tables:
            return {}
        names = [row[1] for row in self.con.execute(f'PRAGMA table_info("{table}")')]
        if column not in names:
            return {}
        # The reasons of a row (check_errors) stand last, and an empty value stays out: a file keeps its digests when it gets this column.
        content = [name for name in sorted(names, key=ERROR_COLUMN.__eq__) if name not in ROW_TIME_COLUMNS
                   and (table not in DIGEST_COLUMNS or name in DIGEST_COLUMNS[table])]
        sql = f'SELECT "{column}",{",".join(chr(34) + name + chr(34) for name in content)} FROM "{table}"'
        rows = self.con.execute(sql + f' WHERE "{column}"=?', (key,)) if key is not None else self.con.execute(sql)
        grouped = {}
        for row in rows:
            values = list(row[1:-1] if content[-1:] == [ERROR_COLUMN] and row[-1] is None else row[1:])
            grouped.setdefault(row[0], []).append(json.dumps(values, ensure_ascii=False, default=str))
        return {f'{table}:{value}': hashlib.sha256('\n'.join(sorted(texts)).encode('utf-8')).hexdigest()
                for value, texts in grouped.items()}

    def record_digests(self):
        """The content digests (digests) of each row of the tables of RECORD_TABLES."""
        result = {}
        for table, column in RECORD_TABLES:
            result.update(self.digests(table, column))
        return result

    def domain_tree(self, domain):
        """The domain and each domain below it (key parent_domain_id of kb_domain)."""
        if 'kb_domain' not in self.tables:
            return set()
        return {row[0] for row in self.con.execute(
            'WITH RECURSIVE tree(domain_id) AS (SELECT domain_id FROM kb_domain WHERE domain_id=? UNION '
            'SELECT d.domain_id FROM kb_domain d JOIN tree t ON d.parent_domain_id=t.domain_id) '
            'SELECT domain_id FROM tree', (domain,))}

    def source_documents(self, source):
        """The documents of the source identifier source of sources.jsonl: the document source or doc:SOURCE, the
        documents of the passages psg:SOURCE:* and of the section sec:SOURCE."""
        documents = self.values(('source_document',), 'SELECT document_id FROM source_document WHERE document_id IN '
                                                      '(?,?)', (source, f'doc:{source}'))
        documents |= self.values(('src_source_passage', 'document_section', 'document_edition'),
                                 'SELECT DISTINCT e.document_id FROM src_source_passage p JOIN document_section s '
                                 'USING(section_id) JOIN document_edition e USING(edition_id) '
                                 'WHERE p.passage_id>=? AND p.passage_id<?', source_passage_range(source))
        documents |= self.values(('document_section', 'document_edition'),
                                 'SELECT e.document_id FROM document_section s JOIN document_edition e '
                                 'USING(edition_id) WHERE s.section_id=?', (f'sec:{source}',))
        return documents

    def page_passages(self, source, pages):
        """The passages psg:SOURCE:* whose locator ends with a page p.N (kb/passages.py) with N in pages: a list of
        page numbers and of ranges [first, last]."""
        if 'src_source_passage' not in self.tables:
            return set()
        found = set()
        for passage, locator in self.con.execute('SELECT passage_id,locator FROM src_source_passage '
                                                 'WHERE passage_id>=? AND passage_id<?', source_passage_range(source)):
            page = LOCATOR_PAGE.search(locator or '')
            if page and any(int(page.group(1)) in (range(item[0], item[1] + 1) if isinstance(item, list)
                                                   else (item,)) for item in pages):
                found.add(passage)
        return found


def check_matches(check, name):
    """True when the check name name covers the check of a finding: name equals the check or a start of it at a
    dot, with or without the first part of the check (the section of the gate, tests or build)."""
    parts = check.split('.')
    return any(text == name or text.startswith(name + '.') for text in (check, '.'.join(parts[1:])))


def is_question(finding):
    return finding['check'].endswith('.cq.not_passed')


def test_file(name):
    """The path of the test module of the test identifier name (unittest discover -s tests)."""
    parts = name.split('.')
    module = parts[-1] if name.startswith('unittest.loader._FailedTest.') else '.'.join(parts[:-2])
    return 'tests/' + module.replace('.', '/') + '.py'


def covers(path, file):
    path = str(path).strip('/')
    return file == path or file.startswith(path + '/')


def in_target(finding, target, domains):
    """The indexes of the target entries that hold the finding. domains: for each target entry of kind domain, the
    domain and the domains below it."""
    found = []
    for index, entry in enumerate(target):
        kind = entry['kind']
        if kind == 'checks':
            hit = any(check_matches(finding['check'], name) for name in entry['names'])
        elif kind == 'questions':
            hit = is_question(finding) and finding['item'] in entry['ids']
        elif kind == 'domain':
            hit = bool(set(finding['refs']['domains']) & domains[index])
        elif kind == 'files':
            hit = finding['cause'] == 'builder' and any(covers(path, test_file(finding['item']))
                                                        for path in entry['paths'])
        else:
            hit = False
        if hit:
            found.append(index)
    return found


def item_matches(item, wanted):
    """True when the item key item equals the item key wanted: a text, or a list whose first cells equal the cells of
    item."""
    have = item if isinstance(item, list) else [item]
    want = [str(cell) for cell in wanted] if isinstance(wanted, list) else [str(wanted)]
    return have == want or (len(want) < len(have) and have[:len(want)] == want)


def reached_by(finding, inputs, scope):
    """The indexes of the input entries that reach the finding. scope: for each input entry of kind sources, the
    documents of its sources; for each input entry of kind pages, the passages of its pages (page_passages). A finding
    with the cause builder serves each input."""
    if finding['cause'] == 'builder':
        return list(range(len(inputs)))
    found = []
    refs = finding['refs']
    for index, entry in enumerate(inputs):
        kind = entry['kind']
        if kind == 'sources':
            hit = bool(set(refs['documents']) & scope[index])
        elif kind == 'pages':
            hit = bool(set(refs.get('passages', ())) & scope[index])
        elif kind == 'terms':
            forms = {form.casefold() for form in entry['forms']}
            hit = bool(forms & (set(refs['forms']) | set(refs['texts'])))
        elif kind == 'open_work':
            hit = any(check_matches(finding['check'], name) for name in entry['checks']) and (
                'items' not in entry or any(item_matches(finding['item'], item) for item in entry['items']))
        elif kind == 'questions':
            hit = is_question(finding) and finding['item'] in entry['ids']
        else:
            hit = False
        if hit:
            found.append(index)
    return found


def sort_key(finding):
    return -finding['affected'], finding['check'], json.dumps(finding['item'], ensure_ascii=False, sort_keys=True)


def step_findings(context):
    """Step findings (module text): the findings of the measures inside the target, DIR/findings.jsonl and
    DIR/iteration-N/findings/findings.json."""
    root, folder, entry, iteration = context['root'], context['folder'], context['entry'], context['iteration']
    measure_out = context['outputs']['measure']
    measures = read_stored(measure_out['measures'])
    found, measured = collect_defects(Path(measure_out['measures']).parent, measures)
    name = context.get('target_name') or target_name_of(entry)
    index = RecordIndex(repo_path(root, entry['db']))
    try:
        domains = {number: index.domain_tree(target['domain_id']) for number, target in enumerate(entry['target'])
                   if target['kind'] == 'domain'}
        inside, outside = [], []
        imported = index.imported_subjects()
        for finding in found.values():
            refs = index.row_refs(finding['rows'])
            cause = finding['cause']
            if cause == 'content' and isinstance(finding['item'], str) and finding['item'] in imported:
                cause = IMPORTED_CAUSE
            record = dict(check=finding['check'], item=finding['item'], cause=cause,
                          measure=finding['measure'], affected=len(finding['rows']),
                          refs={key: sorted(value) for key, value in refs.items()})
            record['target'] = in_target(record, entry['target'], domains)
            (inside if record['target'] else outside).append(record)
    finally:
        index.close()
    inside.sort(key=sort_key)
    outside.sort(key=sort_key)
    path = Path(context['out']) / 'findings.jsonl'
    lines = read_findings(path)
    by_key = {finding_key(line['kb'], line['check'], line['item']): line for line in lines}
    opened, reopened = 0, 0
    for record in inside:
        key = finding_key(entry['kb'], record['check'], record['item'])
        line = by_key.get(key)
        if line is None:
            line = dict(check=record['check'], item=record['item'], kb=entry['kb'], cause=record['cause'],
                        affected=record['affected'], first_iteration=iteration, last_iteration=iteration,
                        status='not fixed', closed_by=None, targets=[name], reopened_by=None, reopen_count=0)
            lines.append(line)
            by_key[key] = line
            opened += 1
        else:
            if line['status'] == 'closed':
                reopen(line, iteration, 'findings', name)
                reopened += 1
            line.update(cause=record['cause'], affected=record['affected'], last_iteration=iteration)
            add_target(line, name)
        record['status'] = line['status']
    # A closed line of another target that the measures before the change report again: the status reopened, and
    # the commits since the iteration that closed it as suspects (section "Several targets in one database").
    other = []
    commit = (context['outputs'].get('start') or {}).get('commit')
    for record in outside:
        line = by_key.get(finding_key(entry['kb'], record['check'], record['item']))
        if line is None or line['status'] != 'closed':
            continue
        reopen(line, iteration, 'findings', name)
        line.update(affected=record['affected'], last_iteration=iteration)
        other.append(dict(check=line['check'], item=line['item'], targets=line['targets'],
                          closed_by=line['closed_by'],
                          **suspect_commits(root, context['out'], line['closed_by'], commit,
                                            (context.get('run_config') or {}).get('max_suspects', MAX_SUSPECTS))))
    write_jsonl(path, lines)
    imported_count = sum(1 for record in inside if record['cause'] == IMPORTED_CAUSE)
    write_json(folder / 'findings.json', dict(iteration=iteration, kb=entry['kb'], measured=measured,
                                              defects=sum(len(f['rows']) for f in found.values()),
                                              findings=len(found), inside_target=len(inside), records=inside,
                                              outside_target=dict(sorted(Counter(
                                                  record['check'] for record in outside).items())),
                                              imported=imported_count, reopened_other_target=other))
    return dict(findings=str(folder / 'findings.json'), file=str(path), count=len(found), inside_target=len(inside),
                opened=opened, reopened=reopened, imported=imported_count, reopened_other_target=len(other))


def input_scope(db, inputs):
    """The scope of reached_by for the input entries inputs on the database db: for each entry of kind sources, the
    documents of its sources; for each entry of kind pages, the passages of its pages."""
    index = RecordIndex(db)
    try:
        scope = {}
        for number, item in enumerate(inputs):
            if item['kind'] == 'sources':
                scope[number] = set().union(*(index.source_documents(source) for source in item['ids']))
            elif item['kind'] == 'pages':
                scope[number] = index.page_passages(item['id'], item['pages'])
        return scope
    finally:
        index.close()


def step_select(context):
    """Step select (module text): the not fixed findings of the target that the input reaches, the failing competency
    questions first, then in the order of the count of affected records, at most findings_per_iteration, into DIR/iteration-N/select/selection.json."""
    root, folder, entry, iteration = context['root'], context['folder'], context['entry'], context['iteration']
    data = read_stored(context['outputs']['findings']['findings'])
    status = {finding_key(line['kb'], line['check'], line['item']): line['status']
              for line in read_jsonl(Path(context['out']) / 'findings.jsonl')}
    inputs = entry['input']
    scope = input_scope(repo_path(root, entry['db']), inputs)
    candidates, reached = [], []
    for record in data['records']:
        if status.get(finding_key(entry['kb'], record['check'], record['item'])) not in OPEN_STATUSES:
            continue
        if record['cause'] == IMPORTED_CAUSE:
            continue
        candidates.append(record)
        record = dict(record, status=status[finding_key(entry['kb'], record['check'], record['item'])],
                      input=reached_by(record, inputs, scope))
        if record['input']:
            reached.append(record)
    # A failing competency question states what a user cannot get from the knowledge base, so it comes first.
    reached.sort(key=lambda record: (not is_question(record), *sort_key(record)))
    count = context['run_config']['findings_per_iteration']
    selected = [{key: record[key] for key in ('check', 'item', 'cause', 'affected', 'status', 'target', 'input')}
                for record in reached[:count]]
    write_json(folder / 'selection.json', dict(iteration=iteration, kb=entry['kb'], findings_per_iteration=count,
                                               not_fixed_in_target=len(candidates), reached=len(reached),
                                               selected=selected))
    return dict(selection=str(folder / 'selection.json'), selected=len(selected), reached=len(reached))


# Task difficulty level and task size (kb/IMPROVEMENT-LOOP.md, section "Task difficulty and task size").
TASKS_FILE = 'tasks.jsonl'
# The highest item count of the task sizes 1 and 2; a task with more items has the task size 3.
TASK_SIZE_LIMITS = ((100, 1), (250, 2))
# The item count of one task of task size 1 after the split of a task of task size 3.
SPLIT_ITEMS = 100
# Task kinds that accept batches: code splits a task of these kinds of task size 3 into tasks of task size 1.
BATCH_KINDS = ('content-change',)
# The line of a prompt file of skills/knowledge-curation/agents/ with the initial task difficulty level and the initial
# task size.
PROMPT_TASK_LINE = re.compile(r'^Initial task difficulty level: ([1-4])\. Initial task size: ([1-3])\.$', re.M)
# Check lists whose items an agent settles by a fixed rule (task difficulty level 2): a check of a triage rule against
# its listed sample, and a run of a listed command on a document. Each other list gives the task difficulty level 3.
# kb/IMPROVEMENT-LOOP.md, section "Initial values", lists this value and the owner decision on it.
LEVEL_2_LISTS = ('triage_rule_unchecked', 'document_without_term_run', 'document_without_recognition')
# The task of step builder-change has no prompt file: its brief (briefs/K.json) holds its rules. Initial task
# difficulty level 3 (a code change) and initial task size 1 until the patch gives its changed lines.
# kb/IMPROVEMENT-LOOP.md, section "Initial values", lists this value and the owner decision on it.
BUILDER_CHANGE_INITIAL = dict(level=3, size=1)
# The task difficulty level of a task that a run with the task difficulty level 3 did not solve on the same input.
ESCALATED_LEVEL = 4
# The results of a task of an earlier iteration that leave its finding or its items unsolved when they are open again:
# an applied change, no change, a failure, no output file, an output file (content-change). The result proposal gives
# no proof: no code applied the change.
UNSOLVED_RESULTS = ('applied', 'no change', 'failed', 'no output', 'done')
# The task identifiers of the agent steps of step content-change: content-change.STEP and content-change.STEP.K (K a
# number, split_task). A new call of the step replaces these lines only; the lines of the review batches, the windows
# and the recoveries of the waiting build step stay for waiting_tasks.
CONTENT_STEP_TASK = re.compile(r'content-change\.(%s)(\.\d+)?' % '|'.join(re.escape(step) for step in build.AGENT_STEPS))


def task_size(count):
    """The task size of a task of count items: 1 for 0 to 100 items, 2 for 101 to 250 items, 3 for more than 250
    items."""
    for limit, size in TASK_SIZE_LIMITS:
        if count <= limit:
            return size
    return 3


def prompt_task_values(prompt):
    """The initial task difficulty level and the initial task size of the prompt file prompt (a path relative to the
    repository of the code, ROOT, or absolute): dict(level, size). ValueError when the file holds no line
    PROMPT_TASK_LINE."""
    path = repo_path(ROOT, prompt)
    match = PROMPT_TASK_LINE.search(path.read_text(encoding='utf-8'))
    if match is None:
        raise ValueError(f'prompt file {path} holds no line "Initial task difficulty level: N. Initial task size: M."')
    return dict(level=int(match.group(1)), size=int(match.group(2)))


def list_level(check):
    """The task difficulty level of the item of a finding with the check name check: 2 for a list of LEVEL_2_LISTS (the
    last part of the check name), else 3."""
    return 2 if check.split('.')[-1] in LEVEL_2_LISTS else 3


def items_level(items):
    """The task difficulty level of the items of a task (each with the key check): the highest level of list_level, or
    None without items."""
    return max((list_level(item['check']) for item in items), default=None)


def rule_reasons(db):
    """The reason texts of the triage rules of the database file db (triage.read_rule_set, triage.reason_of): the
    reasons of the listed rules. An empty set when the rule files cannot be read."""
    try:
        return {triage.reason_of(rule) for rule in triage.read_rule_set(db)['rules']}
    except (OSError, ValueError):
        return set()


def review_batch_level(decisions, reasons):
    """The task difficulty level of a review batch from the reasons of its decisions: 2 (a check against a listed
    rule) when the reason of each decision is a reason of reasons (the listed triage rules), 3 (a review of a decision
    against a source text) when a decision has another reason, None without decisions."""
    if not decisions:
        return None
    return 2 if all(decision.get('reason') in reasons for decision in decisions) else 3


def patch_size(parsed):
    """The actual size of a code change from the parsed patch (parse_patch): the files and the changed lines (removed
    and added lines)."""
    lines = sum(len(lines) for lines in parsed['removed'].values()) + sum(
        len(lines) for lines in parsed['added'].values())
    return {'files': len(parsed['files']), 'changed lines': lines}


def agent_of(config, level):
    """The agent configuration of the task difficulty level level of the run configuration config (key
    difficulty_levels), or None when the run configuration holds no entry for the level."""
    return config['difficulty_levels'].get(str(level))


def make_task(task_id, kind, level, size, actual_size, config, origin, **extra):
    """One line of DIR/iteration-N/tasks.jsonl: task_id, kind, difficulty_level, task_size, actual_size (values with
    units, or None), agent (the agent configuration of the level), origin (runtime: the level or the size comes from a
    runtime fact; prompt: from the prompt file; initial: from BUILDER_CHANGE_INITIAL), result and seconds (None until
    the task ends), and the keys of extra."""
    task = dict(task_id=task_id, kind=kind, difficulty_level=level, task_size=size, actual_size=actual_size,
                agent=agent_of(config, level), origin=origin, result=None, seconds=None)
    if task['agent'] is None:
        task['error'] = f'the run configuration holds no entry {level} of difficulty_levels'
    task.update(extra)
    return task


def split_task(task, items, unit):
    """The tasks of task for its items (a list): task itself when its task size is less than 3 or its kind accepts no
    batches (BATCH_KINDS), else one task of task size 1 for each batch of SPLIT_ITEMS items, with the task identifier
    TASK_ID.K (K from 1), the key items [first, last] (indexes of items, from 0), the actual size {unit: count} and the
    part of the key findings of task for these items."""
    if task['task_size'] < 3 or task['kind'] not in BATCH_KINDS:
        return [task]
    parts = []
    for number, first in enumerate(range(0, len(items), SPLIT_ITEMS), 1):
        part = items[first:first + SPLIT_ITEMS]
        parts.append(dict(task, task_id=f'{task["task_id"]}.{number}', task_size=task_size(len(part)),
                          actual_size={unit: len(part)}, items=[first, first + len(part) - 1], split_of=task['task_id']))
        if 'findings' in task:
            parts[-1]['findings'] = task['findings'][first:first + SPLIT_ITEMS]
    return parts


def content_tasks(step, items, prompt, config, files, unsolved=frozenset()):
    """The tasks of the agent step step of step content-change: items, the items of DIR/iteration-N/content-change/STEP.json
    (runtime fact: the check lists of the items give the level, their count the size), else the initial values of the
    prompt file prompt. files: the keys file (STEP.json) and done_file (the marker file of the build). unsolved: the
    [check, item] pairs of the unsolved tasks of the step of the earlier iterations (unsolved_items, keys of pair_key):
    a task of the level 3 whose items each belong to unsolved gets ESCALATED_LEVEL."""
    initial = prompt_task_values(prompt)
    level = items_level(items) or initial['level']
    findings = [[item['check'], item['item']] for item in items]
    if items and level >= 3 and all(pair_key(*pair) in unsolved for pair in findings):
        level = ESCALATED_LEVEL
    task = make_task(f'content-change.{step}', 'content-change', level,
                     task_size(len(items)) if items else initial['size'], {'rows': len(items)} if items else None,
                     config, 'runtime' if items else 'prompt', step=step, prompt=prompt, findings=findings, **files)
    return split_task(task, items, 'rows')


def next_tasks(next_step, config, db, prompt=None):
    """The tasks of the agents of the waiting step next_step of kb/build.py (key next of the build state): for each
    batch of step decision-review one task (runtime fact: the reasons of its decisions give the level, its count of
    decisions the size), for each window of the inputs one task (runtime fact: its pages give the size, the prompt file
    of the window the level), for each recovery of step pdf-recovery (key recoveries) one task (runtime fact: the pages
    of its window files give the size, else the prompt file; the prompt file gives the level). Other steps give no task
    here."""
    inputs = (next_step or {}).get('inputs') or {}
    step = (next_step or {}).get('step')
    tasks = []
    if inputs.get('batches'):
        reasons = rule_reasons(db)
        initial = prompt_task_values(prompt or build.AGENT_PROMPTS[build.REVIEW_STEP])
        for batch in inputs['batches']:
            decisions = read_stored(batch['input']).get('decisions') or []
            level = review_batch_level(decisions, reasons)
            tasks.append(make_task(f'content-change.{step}.{Path(batch["input"]).stem}', 'content-change',
                                   level or initial['level'], task_size(len(decisions)), {'decisions': len(decisions)},
                                   config, 'runtime', step=step, file=batch['input'], done_file=batch['output']))
    for window in inputs.get('windows') or []:
        initial = prompt_task_values(window.get('prompt') or inputs.get('prompt'))
        pages = window['end_page'] - window['start_page'] + 1
        tasks.append(make_task(f'content-change.{step}.{Path(window["output"]).stem}', 'content-change',
                               initial['level'], task_size(pages), {'pages': pages}, config, 'runtime', step=step,
                               file=window['window_file'], done_file=window['output']))
    for recovery in inputs.get('recoveries') or []:
        initial = prompt_task_values(recovery.get('prompt') or inputs.get('prompt'))
        pages = sum(side['end_page'] - side['start_page'] + 1 for side in recovery.get('outputs') or []
                    if isinstance(side.get('start_page'), int) and isinstance(side.get('end_page'), int))
        tasks.append(make_task(f'content-change.{step}.{recovery["source_id"]}', 'content-change', initial['level'],
                               task_size(pages) if pages else initial['size'], {'pages': pages} if pages else None,
                               config, 'runtime' if pages else 'prompt', step=step, source_id=recovery['source_id'],
                               file=None, done_file=recovery['output']))
    return tasks


def unsolved_tasks(out, iteration, kind):
    """The unsolved tasks of kind kind of the earlier iterations (DIR/iteration-M/tasks.jsonl, M less than iteration):
    the tasks of the level 3 or higher with a result of UNSOLVED_RESULTS."""
    return [task for number in range(1, iteration) for task in read_jsonl(Path(out) / f'iteration-{number}' / TASKS_FILE)
            if task.get('kind') == kind and (task.get('difficulty_level') or 0) >= 3
            and task.get('result') in UNSOLVED_RESULTS]


def unsolved_items(out, iteration, step):
    """The (check, item) pairs of the key findings of the unsolved tasks of the agent step step of step content-change
    of the earlier iterations (unsolved_tasks), each in the form of pair_key."""
    return {pair_key(*pair) for task in unsolved_tasks(out, iteration, 'content-change') if task.get('step') == step
            for pair in task.get('findings') or []}


def pair_key(check, item):
    """The hashable key of a (check, item) pair: the item as JSON text. An item of a gate defect list is a list of
    cells (build.item_key), and a list has no hash."""
    return (check, json.dumps(item, ensure_ascii=False, sort_keys=True))


def builder_files(folder, number):
    """The files of the agents of finding number K of step builder-change in the step folder folder: brief
    (briefs/K.json), patch (changes/K.patch), review (changes/K.review.md) and change (changes/K.json)."""
    folder = Path(folder)
    return dict(brief=folder / 'briefs' / f'{number}.json', patch=folder / 'changes' / f'{number}.patch',
                review=folder / 'changes' / f'{number}.review.md', change=folder / 'changes' / f'{number}.json')


def builder_role(folder, number):
    """The open role of the agents of finding number K of step builder-change from the files that they wrote
    (builder_files): (None, [], []) when the change file exists; else (role, input files, output files): fixer when the
    review file exists (inputs brief, patch, review; outputs patch, change), reviewer when the patch file exists
    (inputs brief, patch; output review), else writer (input brief; output patch). A writer that finds no change
    writes the change file with patch null."""
    files = builder_files(folder, number)
    if files['change'].is_file():
        return None, [], []
    if files['review'].is_file():
        role, inputs, outputs = 'fixer', ('brief', 'patch', 'review'), ('patch', 'change')
    elif files['patch'].is_file():
        role, inputs, outputs = 'reviewer', ('brief', 'patch'), ('review',)
    else:
        role, inputs, outputs = 'writer', ('brief',), ('patch',)
    return role, [str(files[name]) for name in inputs], [str(files[name]) for name in outputs]


def builder_task(context, number, finding):
    """The task of the agents of finding number of step builder-change: the initial values of BUILDER_CHANGE_INITIAL
    (level 3, a code change; size 1 until the patch exists; origin initial: the task has no prompt file), or
    ESCALATED_LEVEL when an unsolved task of an earlier iteration (unsolved_tasks) worked on the same finding (the
    finding stays not fixed: that task did not solve it)."""
    level = BUILDER_CHANGE_INITIAL['level']
    key = dict(check=finding['check'], item=finding['item'])
    escalated = any(task.get('finding') == key
                    for task in unsolved_tasks(context['out'], context['iteration'], 'builder-change'))
    if escalated:
        level = ESCALATED_LEVEL
    folder = context['folder']
    role, inputs, outputs = builder_role(folder, number)
    files = builder_files(folder, number)
    return make_task(f'builder-change.{number}', 'builder-change', level, BUILDER_CHANGE_INITIAL['size'], None,
                     context['run_config'], 'runtime' if escalated else 'initial', rounds=ROUNDS,
                     finding=dict(check=finding['check'], item=finding['item']),
                     file=str(files['brief']), done_file=str(files['change']), role=role, files=inputs,
                     outputs=outputs)


def tasks_path(context):
    return Path(context['out']) / f'iteration-{context["iteration"]}' / TASKS_FILE


def record_tasks(path, tasks, replace_prefix=None, replace=None, keep_started=True):
    """Write tasks into the file path (DIR/iteration-N/tasks.jsonl): a task replaces the line with its task_id, and
    each line whose task_id starts with replace_prefix or matches the pattern replace (fullmatch) leaves the file. With
    keep_started, a task keeps the key started of its earlier line; a task without started gets the time now."""
    lines = read_jsonl(path)
    earlier = {line['task_id']: line for line in lines}
    new_ids = {task['task_id'] for task in tasks}
    kept = [line for line in lines if line['task_id'] not in new_ids
            and not (replace_prefix and line['task_id'].startswith(replace_prefix))
            and not (replace and replace.fullmatch(line['task_id']))]
    for task in tasks:
        before = (earlier.get(task['task_id']) or {}).get('started') if keep_started else None
        task['started'] = before or task.get('started') or now()
    write_jsonl(path, kept + list(tasks))
    return tasks


def task_errors(context, tasks):
    """Write into DIR/iteration-N/to-review.md each task without an agent configuration."""
    for task in tasks:
        if task.get('error'):
            append_review(review_file(context), f'Step {context["step"]}: task {task["task_id"]} without agent',
                          f'Iteration {context["iteration"]}, task `{task["task_id"]}` (task difficulty level '
                          f'{task["difficulty_level"]}): {task["error"]}. File: `{tasks_path(context)}`.')


def finish_tasks(path):
    """Set result and seconds of each task of the file path with result None: result done and the seconds from started
    to the time of the done file when the key done_file names a file that exists, else result no output."""
    lines = read_jsonl(path)
    changed = False
    for task in lines:
        if task.get('result') is not None:
            continue
        done = paths.local(task['done_file']) if task.get('done_file') else None
        if done is not None and done.is_file():
            end = datetime.fromtimestamp(done.stat().st_mtime, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            task.update(result='done', seconds=seconds_between(task.get('started'), end))
        else:
            task['result'] = 'no output'
        changed = True
    if changed:
        write_jsonl(path, lines)
    return lines


# The commands of kb/ontology.py whose lists name the check lists of the agent steps (build.STEP_CHECKS).
CHECK_COMMANDS = ('closure', 'coverage', 'structure')
# Options of kb/build.py that the step content-change takes from the build state (build.RUN_OPTIONS), with the name of
# the option. extractions is optional: the value null gives no option.
BUILD_OPTIONS = (('db', '--db'), ('source_list', '--source-list'), ('max_ocr_agents', '--max-ocr-agents'),
                 ('short_pdf_pages', '--short-pdf-pages'), ('domain', '--domain'), ('domain_label', '--domain-label'))
BUILD_RERUN_OUTPUT = 'build-rerun.txt'
CONTENT_CHANGE_FILE = 'content-change.json'
# Keys of content-change.json that the run of kb/build.py gives. build_runs: the count of runs of kb/build.py of the
# step (the run with --rerun and each run without --rerun after a wait at an agent step).
BUILD_RUN_KEYS = ('command', 'returncode', 'build_status', 'next_step', 'reruns_before', 'resumed', 'build_runs')


def build_step_of(finding):
    """The agent step of kb/build.py of a finding (module text, step content-change): None for the cause builder; the
    first agent step of build.STEP_CHECKS whose lists name the list COMMAND.LIST of the last 2 parts of the check
    name; else the last agent step."""
    if finding['cause'] == 'builder':
        return None
    parts = finding['check'].split('.')
    if len(parts) >= 2 and parts[-2] in CHECK_COMMANDS:
        for step in build.AGENT_STEPS:
            names = build.STEP_CHECKS.get(step, {}).get(parts[-2], ())
            if names is not None and parts[-1] in names:
                return step
    return list(build.AGENT_STEPS)[-1]


def first_build_step(findings):
    """The first build step of the findings in the order of build.AGENT_STEPS, or None."""
    order = list(build.AGENT_STEPS)
    steps = {build_step_of(finding) for finding in findings} - {None}
    return min(steps, key=order.index) if steps else None


# The first build step of kb/build.py that reads a source file of the source list (step content-change).
EXTRACT_STEP = 'extract'


def unbuilt_sources(build_out, inputs):
    """The source ids of the input entries of the kinds sources and pages that the file manifest.json of the build
    folder build_out lacks (module text, step content-change), in input order. A build folder without manifest.json
    gives no source id: step extract has not run there, and the build runs it in its own order."""
    manifest = Path(build_out) / 'manifest.json'
    if not manifest.is_file():
        return []
    built = {entry.get('id') for entry in json.loads(manifest.read_text(encoding='utf-8')).get('files') or []
             if isinstance(entry, dict)}
    ids = []
    for item in inputs:
        if item.get('kind') == 'sources':
            ids.extend(item.get('ids') or [])
        elif item.get('kind') == 'pages' and item.get('id'):
            ids.append(item['id'])
    return [source for source in dict.fromkeys(ids) if source not in built]


# Keys of the build state whose values name files of the build folder (kb/build.py).
BUILD_PATH_KEYS = ('reruns', 'step_checks', 'step_checks_before_rerun', 'records')


def build_state_strings(value):
    """Each string inside value (a value of the build state), with the string that comes before it in its list."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str):
                yield item, key
            else:
                yield from build_state_strings(item)
    elif isinstance(value, list):
        before = None
        for item in value:
            if isinstance(item, str):
                yield item, before
            else:
                yield from build_state_strings(item)
            before = item if isinstance(item, str) else None


def other_build_folder(build_state, build_out):
    """The first path of the keys BUILD_PATH_KEYS of the build state build_state that names another build folder than
    build_out, or None. A path names another build folder when it is the value of a key out, of an option --out or of
    a prefix out=, or when it lies outside build_out and build_out holds the same file under the same last 2 or more
    parts of the path (a copy of a build folder after a run of kb/build.py --out COPY)."""
    out = Path(build_out).resolve()
    for key in BUILD_PATH_KEYS:
        for text, before in build_state_strings(build_state.get(key)):
            if text.startswith('out='):
                text, before = text[len('out='):], 'out'
            if not Path(text).is_absolute() and '/' not in text:
                continue
            path = paths.local(text).resolve()
            if path == out or out in path.parents:
                continue
            if before in ('out', '--out'):
                return text
            parts = path.parts
            if any(out.joinpath(*parts[start:]).exists() for start in range(1, len(parts) - 1)):
                return text
    return None


def build_rerun_command(build_state, build_out, db, step):
    """The command kb/build.py --rerun STEP with the options of the build state build_state (BUILD_OPTIONS); step None
    gives no option --rerun. ValueError for a missing option, for a database other than db, for a build folder (key
    out) other than build_out, or for a path of another build folder (other_build_folder)."""
    missing = [key for key, _ in BUILD_OPTIONS if build_state.get(key) in (None, '')]
    if missing:
        raise ValueError(f'{Path(build_out) / build.STATE_FILE} holds no value of {", ".join(missing)}; kb/build.py '
                         f'--rerun needs the options of the build')
    if paths.local(build_state['db']).resolve() != Path(db).resolve():
        raise ValueError(f'{Path(build_out) / build.STATE_FILE} holds the database {build_state["db"]}; the iteration '
                         f'file names the database {db}')
    if build_state.get('out') not in (None, '') and paths.local(build_state['out']).resolve() != Path(build_out).resolve():
        # The iteration runs in place (kb/IMPROVEMENT-LOOP.md, section "Improvement in place"): a copy of a build
        # folder keeps the paths of its original folder in its build state.
        raise ValueError(f'{Path(build_out) / build.STATE_FILE} holds the build folder {build_state["out"]}; the '
                         f'iteration file names the build folder {build_out}; the iteration runs in place on the '
                         f'build folder of the build state')
    other = other_build_folder(build_state, build_out)
    if other is not None:
        raise ValueError(f'{Path(build_out) / build.STATE_FILE} names the path {other} of another build folder; the '
                         f'iteration file names the build folder {build_out}; the iteration runs in place on the '
                         f'build folder of the build state')
    command = [sys.executable, '-B', str(Path(build.__file__).resolve())]
    for key, option in BUILD_OPTIONS:
        command += [option, str(paths.local(build_state[key]) if key in ('db', 'source_list') else build_state[key])]
    if build_state.get('extractions') is not None:
        command += ['--extractions', str(paths.local(build_state['extractions']))]
    command += ['--out', str(build_out)]
    return command if step is None else command + ['--rerun', step]


def rerun_done(previous, build_state, step):
    """True when the earlier call of the step content-change (previous: its content-change.json) ran kb/build.py
    --rerun step: previous names step as first build step and the build state holds an entry of reruns with step at
    the index reruns_before of previous."""
    before = previous.get('reruns_before')
    reruns = build_state.get('reruns') or []
    return (previous.get('build_step') == step and isinstance(before, int) and not isinstance(before, bool)
            and 0 <= before < len(reruns) and isinstance(reruns[before], dict) and reruns[before].get('step') == step)


def agent_wait(build_state):
    """The output files of the agents of the agent step at which the build state build_state of kb/build.py waits: the
    output file of each batch of step decision-review, else the marker file of the step (key next of the build state).
    None when the build state names no wait at an agent step (build.AGENT_STEPS)."""
    if not isinstance(build_state, dict) or build_state.get('status') != 'waiting':
        return None
    next_step = build_state.get('next')
    if not isinstance(next_step, dict) or next_step.get('step') not in build.AGENT_STEPS:
        return None
    if next_step['step'] == build.REVIEW_STEP:
        return [str(batch['output']) for batch in (next_step.get('inputs') or {}).get('batches') or []
                if isinstance(batch, dict) and batch.get('output')]
    return [str(next_step['marker'])] if next_step.get('marker') else []


def build_wait(build_state, state_file):
    """The files that the build of the build state build_state waits for: None when the build state holds the status
    complete. Else the output files of the agents of the waiting agent step (agent_wait), else the result file of a
    stop at step language-check (kb/build.py LANGUAGE_STEP), else the output files of the windows and the recoveries of
    the key next and its marker file, else the build state file state_file. Steps
    measure-after, close and report run only after a build with the status complete or after the file
    DIR/iteration-N/content-change/end-wait.json (END_WAIT_FILE)."""
    if isinstance(build_state, dict) and build_state.get('status') == 'complete':
        return None
    waiting = agent_wait(build_state)
    if waiting:
        return waiting
    next_step = build_state.get('next') if isinstance(build_state, dict) else None
    files = []
    if isinstance(next_step, dict) and next_step.get('step') == build.LANGUAGE_STEP:
        # A stop at step language-check waits for its result file (kb/build.py LANGUAGE_RESULT).
        result = (next_step.get('inputs') or {}).get('result')
        if result:
            return [str(result)]
    if isinstance(next_step, dict):
        inputs = next_step.get('inputs') if isinstance(next_step.get('inputs'), dict) else {}
        files += [str(unit['output']) for unit in (inputs.get('windows') or []) + (inputs.get('recoveries') or [])
                  if isinstance(unit, dict) and unit.get('output')]
        if next_step.get('marker'):
            files.append(str(next_step['marker']))
    return files or [str(state_file)]


def end_wait_outputs(context, summary, build_state, missing):
    """Finish step content-change at the file DIR/iteration-N/content-change/end-wait.json (END_WAIT_FILE) while the
    build waits: content-change.json gets the keys end_wait (the path of the file), open_units (the missing output
    files of the agents), build_status and next_step of the build state. The open units stay open work of the build;
    to-review.md names them. Result: the outputs of the step."""
    folder = context['folder']
    next_step = (build_state.get('next') or {}) if isinstance(build_state, dict) else {}
    summary.update(end_wait=str(folder / END_WAIT_FILE), open_units=list(missing),
                   build_status=build_state.get('status') if isinstance(build_state, dict) else None,
                   next_step=next_step.get('step') if isinstance(next_step, dict) else None)
    write_json(folder / CONTENT_CHANGE_FILE, summary)
    append_review(review_file(context), 'Step content-change: end of the wait',
                  f'Iteration {context["iteration"]}: the file `{folder / END_WAIT_FILE}` ends the wait of the build '
                  f'with the status `{summary["build_status"]}` at the build step `{summary["next_step"]}`. Open '
                  f'units (open work of the build): {", ".join(f"`{name}`" for name in missing) or "none"}.')
    return dict(content_change=str(folder / CONTENT_CHANGE_FILE), build_step=summary['build_step'],
                agent_steps=summary['agent_steps'], files=summary['files'], build_status=summary['build_status'],
                next_step=summary['next_step'], end_wait=summary['end_wait'], open_units=summary['open_units'])


def waiting_tasks(context, next_step, db):
    """Replace the task of the waiting agent step next_step of kb/build.py in DIR/iteration-N/tasks.jsonl with the tasks
    of its batches or windows (next_tasks). A failure writes into to-review.md and stops nothing."""
    try:
        tasks = next_tasks(next_step, context['run_config'], db)
    except Exception as error:  # the tasks of the step stay; the build run stays valid
        append_review(review_file(context), 'Step content-change: tasks of the waiting build step',
                      f'Iteration {context["iteration"]}: {type(error).__name__}: {error}. File: '
                      f'`{tasks_path(context)}`.')
        return []
    if tasks:
        task_errors(context, record_tasks(tasks_path(context), tasks,
                                          replace=re.compile(rf'content-change\.{re.escape(next_step["step"])}(\..+)?')))
    return tasks


def step_content_change(context):
    """Step content-change (module text): the files DIR/iteration-N/content-change/STEP.json of the agent steps with
    the items of the input inside the target, then kb/build.py --rerun from the first build step."""
    root, folder, entry, iteration = context['root'], context['folder'], context['entry'], context['iteration']
    db, build_out = repo_path(root, entry['db']), repo_path(root, entry['build_out'])
    selection = read_stored(context['outputs']['select']['selection'])
    data = read_stored(context['outputs']['findings']['findings'])
    status = {finding_key(line['kb'], line['check'], line['item']): line['status']
              for line in read_jsonl(Path(context['out']) / 'findings.jsonl')}
    selected = {finding_key(entry['kb'], record['check'], record['item']) for record in selection['selected']}
    first = first_build_step([record for record in selection['selected'] if record['cause'] != 'builder'])
    unbuilt = unbuilt_sources(build_out, entry['input'])
    if unbuilt:
        # A source of the input without an entry of manifest.json: the rerun starts at step extract, so that the
        # steps extract, spans and load give the passages of the source to the agent steps.
        first = EXTRACT_STEP
    summary = dict(iteration=iteration, kb=entry['kb'], build_step=first, agent_steps=[], files={}, items={},
                   command=None, returncode=None, build_status=None, next_step=None, unbuilt_sources=unbuilt)
    if first is None:
        summary['reason'] = 'no selected finding names a build step: the step runs no build'
        write_json(folder / CONTENT_CHANGE_FILE, summary)
        return dict(content_change=str(folder / CONTENT_CHANGE_FILE), build_step=None, agent_steps=[], files={})
    summary_file = folder / CONTENT_CHANGE_FILE
    previous = json.loads(summary_file.read_text(encoding='utf-8')) if summary_file.is_file() else {}
    order = list(build.AGENT_STEPS)
    agent_steps = order[order.index(first):] if first in order else order
    scope = input_scope(db, entry['input'])
    items = {step: [] for step in agent_steps}
    for record in data['records']:
        key = finding_key(entry['kb'], record['check'], record['item'])
        step = build_step_of(record)
        if status.get(key) not in OPEN_STATUSES or step not in items or record['cause'] == IMPORTED_CAUSE:
            continue
        reached = reached_by(record, entry['input'], scope)
        if not reached:
            continue
        items[step].append(dict({name: record[name] for name in ('check', 'item', 'cause', 'affected', 'refs',
                                                                 'target')},
                                status=status[key], input=reached, selected=key in selected))
    for step in agent_steps:
        path = folder / f'{step}.json'
        write_json(path, dict(iteration=iteration, kb=entry['kb'], step=step, prompt=build.AGENT_PROMPTS[step],
                              db=str(db), build_out=str(build_out), input=entry['input'], target=entry['target'],
                              target_name=context.get('target_name') or target_name_of(entry),
                              items=items[step]))
        summary['files'][step] = str(path)
        summary['items'][step] = len(items[step])
    summary['agent_steps'] = agent_steps
    tasks = []
    for step in agent_steps:
        marker = None if step == build.REVIEW_STEP else str(build_out / 'agent-done' / f'{step}.json')
        tasks += content_tasks(step, items[step], build.AGENT_PROMPTS[step], context['run_config'],
                               dict(file=summary['files'][step], done_file=marker),
                               unsolved_items(context['out'], iteration, step))
    task_errors(context, record_tasks(tasks_path(context), tasks, replace=CONTENT_STEP_TASK))
    # The keys of the build run of an earlier call stay in content-change.json until the decision of the resume.
    write_json(folder / CONTENT_CHANGE_FILE, dict(summary, **{key: previous[key] for key in BUILD_RUN_KEYS
                                                            if key in previous}))
    state_file = build_out / build.STATE_FILE
    build_state = json.loads(state_file.read_text(encoding='utf-8')) if state_file.is_file() else {}
    resumed = rerun_done(previous, build_state, first)
    if resumed and previous.get('returncode') == 0:
        # kb/build.py --rerun ran in the earlier call with the exit code 0: no second --rerun.
        stored = dict(summary, **{key: previous[key] for key in BUILD_RUN_KEYS if key in previous})
        waiting = build_wait(build_state, state_file)
        if waiting is None:
            # The build state holds the status complete: the stored summary with the status of the build state.
            stored.update(build_status=build_state.get('status'),
                          next_step=(build_state.get('next') or {}).get('step'))
            write_json(summary_file, stored)
            waiting_tasks(context, build_state.get('next'), db)
            return dict(content_change=str(summary_file), build_step=first, agent_steps=agent_steps,
                        files=summary['files'], build_status=stored['build_status'], next_step=stored['next_step'])
        missing = [path for path in waiting if not paths.local(path).is_file()]
        if missing:
            # The agents of the waiting build step have not written each output file: no build run.
            write_json(summary_file, stored)
            waiting_tasks(context, build_state.get('next'), db)
            if (folder / END_WAIT_FILE).is_file():
                return end_wait_outputs(context, stored, build_state, missing)
            raise AgentsPending(missing)
        # Each output file of the agents of the waiting build step exists: kb/build.py without --rerun continues
        # the build from its build state.
    command = build_rerun_command(build_state, build_out, db, None if resumed else first)
    summary.update(command=command, resumed=resumed,
                   build_runs=(previous.get('build_runs') or 1 if resumed else 0) + 1,
                   reruns_before=previous['reruns_before'] if resumed else len(build_state.get('reruns') or []))
    write_json(folder / CONTENT_CHANGE_FILE, summary)
    result = run_child(command, root, output=folder / BUILD_RERUN_OUTPUT, kind='build')
    summary['returncode'] = result.returncode
    state = {}
    if result.returncode == 0:
        state = json.loads(result.stdout)
        summary['build_status'] = state.get('status')
        summary['next_step'] = (state.get('next') or {}).get('step')
        waiting_tasks(context, state.get('next'), db)
    write_json(folder / CONTENT_CHANGE_FILE, summary)
    if result.returncode != 0:
        run = 'kb/build.py' if resumed else f'kb/build.py --rerun {first}'
        raise ValueError(f'{run} gave the exit code {result.returncode}: '
                         f'{result.stderr.strip()[-500:]} (output {folder / BUILD_RERUN_OUTPUT})')
    waiting = build_wait(state, state_file)
    if waiting is not None:
        # The build has another status than complete: the step waits for the output files of the agents of the
        # waiting build step, until the file end-wait.json ends the wait.
        missing = [path for path in waiting if not paths.local(path).is_file()]
        if (folder / END_WAIT_FILE).is_file():
            return end_wait_outputs(context, summary, state, missing)
        raise AgentsPending(missing or [state_file])
    return dict(content_change=str(folder / CONTENT_CHANGE_FILE), build_step=first, agent_steps=agent_steps,
                files=summary['files'], build_status=summary['build_status'], next_step=summary['next_step'])


BUILDER_CHANGE_FILE = 'builder-change.json'
# Keys of a change file of the agents of step builder-change; patch is the path of a unified diff or null (no change).
CHANGE_KEYS = ('finding', 'patch', 'tests', 'reason', 'evidence', 'cause')
PROPOSAL_KEYS = ('proposal_id', 'iteration', 'finding', 'files', 'patch', 'tests', 'test_result', 'reason',
                 'evidence', 'scope', 'kb', 'target_name', 'finding_keys', 'cause')
# Scope of a change (kb/IMPROVEMENT-LOOP.md, section "Changes to code, skills, scripts, instructions and commands"):
# the folders of a knowledge base NAME besides its own folder, and the count of targets that a generic change needs.
KB_SCOPE_FOLDERS = ('tests', 'src', 'sources')
MIN_GENERIC_TARGETS = 2
# A finding with the check LOG_CHECK is an issue of the project log (kb/engine_loop.py), and its key occurrences is the
# count of the log. The key affected of a finding counts records and never occurrences.
LOG_CHECK = 'log.issue'
MIN_OCCURRENCES = 2
GENERIC_RULE = ('a change of generic code, of a prompt file or of a generic rule file needs a finding with the same '
                f'cause in at least {MIN_GENERIC_TARGETS} targets, or an issue of the project log with at least '
                f'{MIN_OCCURRENCES} occurrences')
# The folders of the tests of a change (loop_custody.test_search_roots), and the outcomes from the worst to the best.
TEST_FOLDERS = ('tests', 'installers/multiclient/tests')
OUTCOME_ORDER = ('error', 'failure', 'unexpected_success', 'skipped', 'expected_failure', 'passed')
FAILED_OUTCOMES = OUTCOME_ORDER[:3]
# Causes of a finding whose check name alone gives the same cause; each other cause needs the same check and item.
CHECK_CAUSES = ('content', 'unclassified')
# The commit lock of the process: one apply and one commit at a time (kb/IMPROVEMENT-LOOP.md, section "Git").
COMMIT_LOCK = threading.RLock()
HUNK = re.compile(r'^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@')
GIT_HEADER = re.compile(r'^diff --git a/(\S+) b/(\S+)$')
# An added line that removes or renames a table, a column, a view, an index or a trigger.
# SQL_GAP is the space between two words of a statement: white space and comments.
SQL_GAP = r'(?:\s|/\*[\s\S]*?\*/|--[^\n]*\n)+'
SCHEMA_REMOVAL = re.compile(rf'\b(DROP{SQL_GAP}(TABLE|COLUMN|VIEW|INDEX|TRIGGER)|RENAME{SQL_GAP}(TO|COLUMN))\b', re.I)
# A statement ALTER TABLE NAME DROP ... or ALTER TABLE NAME RENAME ... over one line or several lines. NAME can hold a
# schema prefix, quotation marks, brackets, backticks or a placeholder {name}.
SQL_NAME = r'(?:\\?"[^"\n]+"|\\?\'[^\'\n]+\'|\[[^\]\n]+\]|`[^`\n]+`|\{[^}\n]*\}|\w+)'
ALTER_REMOVAL = re.compile(rf'\bALTER{SQL_GAP}TABLE{SQL_GAP}(?:IF{SQL_GAP}EXISTS{SQL_GAP})?{SQL_NAME}'
                           rf'(?:\s*\.\s*{SQL_NAME})?{SQL_GAP}(?:DROP|RENAME)\b[^;\n]*', re.I)
# A line of a table definition in any file: a CREATE TABLE text or a column definition NAME TYPE.
TABLE_LINE = re.compile(r'\bCREATE\s+TABLE\b|^\s*\w+\s+(TEXT|INTEGER|REAL|BLOB|NUMERIC)\b', re.I)
# A stored key in a line of a .json or .jsonl file.
JSON_KEY = re.compile(r'"(\w+)"\s*:')
# A stored key in a line of a .py file: a quoted key of a dict text, a quoted subscript, a keyword of dict(...).
PY_KEYS = (re.compile(r'[\'"](\w+)[\'"]\s*:'), re.compile(r'\[[\'"](\w+)[\'"]\]'))
PY_DICT_KEYWORD = re.compile(r'\b(\w+)=(?!=)')


def parse_patch(text):
    """The files, the removed lines and the added lines of the unified diff text: dict(files, removed, added), with
    removed and added as dicts from file to the list of lines. A file is a path relative to the repository root
    (prefix a/ or b/ removed); a rename gives both paths."""
    files, removed, added = [], {}, {}
    old = new = 0
    source = current = None
    for line in text.splitlines():
        if old > 0 or new > 0:
            tag = line[:1]
            if tag == '-':
                removed.setdefault(current, []).append(line[1:])
                old -= 1
            elif tag == '+':
                added.setdefault(current, []).append(line[1:])
                new -= 1
            elif tag != '\\':
                old, new = old - 1, new - 1
            continue
        hunk = HUNK.match(line)
        if hunk:
            old = int(hunk.group(1)) if hunk.group(1) is not None else 1
            new = int(hunk.group(2)) if hunk.group(2) is not None else 1
            continue
        header = GIT_HEADER.match(line)
        names = []
        if header:
            names = list(header.groups())
            source = current = header.group(2)
        elif line.startswith(('--- ', '+++ ')):
            name = line[4:].split('\t')[0].strip()
            if name != '/dev/null':
                name = name[2:] if name.startswith(('a/', 'b/')) else name
                names = [name]
                if line.startswith('--- '):
                    source = current = name
                else:
                    current = name
            elif line.startswith('+++ '):
                current = source
        for name in names:
            if name not in files:
                files.append(name)
    return dict(files=files, removed=removed, added=added)


def stored_keys(file, line):
    """The stored keys of a line of the file: the keys of JSON_KEY in a .json or .jsonl file, the keys of PY_KEYS and,
    in a line with dict(, the keywords of PY_DICT_KEYWORD in a .py file."""
    name = str(file)
    if name.endswith(('.json', '.jsonl')):
        return JSON_KEY.findall(line)
    if not name.endswith('.py'):
        return []
    keys = [key for pattern in PY_KEYS for key in pattern.findall(line)]
    if 'dict(' in line:
        keys += PY_DICT_KEYWORD.findall(line)
    return keys


def schema_reasons(parsed):
    """The reasons that keep a change a proposal also with apply_changes true (kb/IMPROVEMENT-LOOP.md: a change that
    renames or removes a table, a column or a stored key):
    a removed or changed line of a .sql file, and a removed or changed line of a table definition (TABLE_LINE) of
    another file (a change that only adds a table or a column removes no line; a trailing comma counts as no change);
    a removed stored key (stored_keys) of a .json, .jsonl or .py file that no added line of the same file holds;
    an added line with DROP or RENAME of a table, a column, a view, an index or a trigger;
    an added statement ALTER TABLE NAME DROP or RENAME, also over several lines (ALTER_REMOVAL). A statement that a
    program joins from several string parts on several lines gives no reason."""
    reasons = []
    for file, lines in parsed['removed'].items():
        added = parsed['added'].get(file, [])
        kept = {line.strip().rstrip(',') for line in added}
        sql = str(file).endswith('.sql')
        gone = [line.strip() for line in lines
                if line.strip() and line.strip().rstrip(',') not in kept
                and (sql and not line.strip().startswith('--') or not sql and TABLE_LINE.search(line))]
        if gone:
            reasons.append(f'{file}: the change removes or changes the line {gone[0]!r} (a table or a column)')
        added_text = '\n'.join(added)
        keys = []
        for line in lines:
            for key in stored_keys(file, line):
                if key not in keys and not re.search(rf'\b{re.escape(key)}\b', added_text):
                    keys.append(key)
        if keys:
            reasons.append(f'{file}: the change removes or renames the stored keys {", ".join(keys)}')
    for file, lines in parsed['added'].items():
        for line in lines:
            if SCHEMA_REMOVAL.search(line):
                reasons.append(f'{file}: the change adds the line {line.strip()!r} (removal or rename)')
        text = '\n'.join(lines)
        for match in ALTER_REMOVAL.finditer(text):
            first, last = (text.count('\n', 0, position) for position in (match.start(), match.end()))
            if not any(SCHEMA_REMOVAL.search(line) for line in lines[first:last + 1]):
                reasons.append(f'{file}: the change adds the statement {" ".join(match.group(0).split())!r} (removal or '
                               f'rename)')
    return reasons


def path_errors(files):
    """The refusal texts of the files of a patch: an absolute path, a path with .., a path under tmp/ or _local/."""
    errors = []
    for name in files:
        path = Path(name)
        if path.is_absolute() or '..' in path.parts or not path.parts:
            errors.append(f'{name}: no path relative to the repository root')
        elif path.parts[0] in OUT_FOLDERS:
            errors.append(f'{name}: a path under {path.parts[0]}/ is no tracked file of a change')
    return errors


def change_tests(tree, files, tests):
    """The test identifiers of a change: the identifiers tests, then the test module of each changed file: a file
    tests/.../test_X.py gives the module of its path below tests/; a file .../X.py gives test_X when tree/tests/test_X.py
    exists."""
    ids = [name for name in tests]
    for name in files:
        path = Path(name)
        if path.suffix != '.py':
            continue
        if path.parts[0] == 'tests' and path.name.startswith('test_'):
            module = '.'.join(path.with_suffix('').parts[1:])
        elif (Path(tree) / 'tests' / f'test_{path.stem}.py').is_file():
            module = f'test_{path.stem}'
        else:
            continue
        if module not in ids:
            ids.append(module)
    return ids


def copy_tracked(root, tree, revision='HEAD'):
    """Write each tracked file of the commit revision (default HEAD) of the repository root into the folder tree, without
    the databases kb/**/*.sqlite3: a knowledge base has one database file, and it stays in root. Make tree a Git repository of its own (git apply in tree then reads the paths from tree). The copy holds no
    uncommitted change of the working tree: the tests of a trial see the tree of the commit of the change (HEAD and the
    patch). The command reads the commit into a temporary index file beside tree; the index of root stays unchanged."""
    tree = Path(tree).resolve()
    tree.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, GIT_INDEX_FILE=str(tree.parent / 'trial.index'))
    try:
        for args in (['read-tree', revision], ['rm', '-r', '-q', '-f', '--cached', '--ignore-unmatch', '--', ':(top,glob)kb/**/*.sqlite3'],
                     ['checkout-index', '-a', '-f', f'--prefix={tree}/']):
            done = subprocess.run(['git', '-C', str(root), *args], env=env, capture_output=True, text=True)
            if done.returncode != 0:
                raise ValueError(f'git {" ".join(args)}: {done.stderr.strip()}')
    finally:
        Path(env['GIT_INDEX_FILE']).unlink(missing_ok=True)
    made = subprocess.run(['git', 'init', '-q', str(tree)], capture_output=True, text=True)
    if made.returncode != 0:
        raise ValueError(f'git init {tree}: {made.stderr.strip()}')


def leave_out_settings(tree):
    """Delete each settings file .env and .env.* of the disposable copy tree. The sandbox denies the read of these files,
    and a program that finds one stops with a PermissionError. Without the file, kb/settings.py uses the default values of
    the code. The tracked example loop_sandbox.EXAMPLE_SETTINGS stays. A link stays: loop_sandbox.private_paths refuses the
    tree with it."""
    for path in list(Path(tree).rglob('.env*')):
        if path.relative_to(tree) == loop_sandbox.EXAMPLE_SETTINGS:
            continue
        if (path.name == '.env' or path.name.startswith('.env.')) and path.is_file() and not path.is_symlink():
            path.unlink()


NO_SANDBOX = '--no-sandbox'


class ProofFailure(ValueError):
    """Keep the failed proof operation and its completed comparison results."""

    def __init__(self, reason, code, operation, *, completed=None):
        super().__init__(reason)
        self.details = dict(code=code, operation=operation, completed=completed or {})


def run_tests(tree, ids, output, required=(), *, in_place=False):
    """Run the tests ids in the folder tree (tree/tests is on the module path, so the identifiers of unittest discover
    -s tests resolve). required: the tests of the finding; each one also runs. passed needs the exit code 0, at least
    one test with the outcome passed, and the outcome passed for each test of required (benchmark.test_outcome). The
    tests run in the sandbox of kb/loop_sandbox.py. Without a sandbox no test runs, and reason names the cause and the
    option NO_SANDBOX. in_place: tree is the project itself, which the tests cannot write (loop_sandbox.run).
    Result: isolation (the name of the sandbox program, or none), ids, returncode, ran, passed_count,
    skipped, outcomes, finding_test (identifier to outcome), passed, output, and reason when passed is false."""
    ids = list(dict.fromkeys([*ids, *(benchmark.test_scope(item) or item for item in required)]))
    if not ids:
        return dict(ids=[], returncode=None, ran=0, passed=False, output=None, reason='the change names no test')
    try:
        for name in ids:
            loop_custody.validate_test_id(Path(tree).resolve(), name)
    except ValueError as error:
        return dict(ids=ids, returncode=None, ran=0, passed=False, output=None, reason=str(error),
                    failure_code='invalid_test')
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join(str(p) for p in loop_custody.test_search_roots(tree))
    context = CHILD_CONTEXT.get()
    isolation = dict(isolation='none', option=NO_SANDBOX)
    if context['sandbox'] or os.environ.get('IMPROVEMENT_LOOP_PRESERVE_HISTORY') == '1':
        try:
            with running_record(['sandboxed tests', *ids], os.getpid(), 'trial', output):
                timeout = context['limits'].get('trial')
                deadline = context.get('trial_deadline')
                if deadline is not None:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise loop_sandbox.SandboxTimeout('DreamOn elapsed budget reached before the sandbox test', '')
                    timeout = left if timeout is None else min(timeout, left)
                result = loop_sandbox.run(tree, ids, timeout=timeout, **({'in_place': True} if in_place else {}))
        except loop_sandbox.SandboxTimeout as error:
            Path(output).write_text(error.args[1], encoding='utf-8')
            return dict(ids=ids, returncode=None, ran=0, passed=False, output=str(output),
                        failure_code='proof_timeout',
                        reason=f'{error.args[0]} (key time_limits.trial of the run configuration, output {output})')
        except loop_sandbox.SandboxUnavailable as error:
            Path(output).write_text(f'Test sandbox unavailable: {error}\n', encoding='utf-8')
            return dict(ids=ids, returncode=126, ran=0, passed=False, output=str(output), isolation=None,
                        sandbox_unavailable=True, failure_code='sandbox_unavailable',
                        reason=f'no test ran: the test sandbox is not available ({error}). '
                        f'The option {NO_SANDBOX} of the command runs the tests of a patch with all rights of the user')
        isolation = dict(isolation=result.isolation)
        Path(output).write_text(result.stdout + result.stderr, encoding='utf-8')
    else:
        result = run_with_outcomes([sys.executable, '-B', '-c', TOKEN_RUNNER + loop_sandbox.NAMED_TESTS, *ids], tree,
                                   output, env, 'trial')
    ran = RAN_TESTS.search(result.stderr)
    outcomes = result.outcomes
    counts = Counter((outcomes or {}).values())
    record = dict(ids=ids, **isolation, returncode=result.returncode, ran=int(ran.group(1)) if ran else 0,
                  passed_count=counts['passed'], skipped=counts['skipped'], outcomes=outcomes,
                  finding_test={item: benchmark.test_outcome(outcomes, item) for item in required}, passed=False,
                  output=str(output))
    open_items = [f'the test of the finding {item} has the outcome {outcome}'
                  for item, outcome in record['finding_test'].items() if outcome != 'passed']
    if outcomes is None:
        record['failure_code'] = 'test_outcome_unavailable'
        record['reason'] = (f'the test process gave no outcome of its tests (exit code {result.returncode}, output '
                            f'{output})')
    elif result.returncode != 0:
        record['reason'] = '; '.join([f'the tests of the change failed (exit code {result.returncode}, output '
                                      f'{output})', *open_items])
    elif open_items:
        record['reason'] = f'{"; ".join(open_items)} (output {output})'
    elif not counts['passed']:
        record['reason'] = f'no test of the change passed: {dict(counts)} (output {output})'
    else:
        record['passed'] = True
    return record


def test_items(keys):
    """The items of the finding keys whose check is a test (check name tests.KIND)."""
    return [key['item'] for key in keys if str(key.get('check')).startswith(f'{MEASURE_PREFIX["tests"]}.')
            and isinstance(key.get('item'), str)]


def trial(root, patch, files, tests, folder, required=(), part=None, *, precheck=True, named_first=False):
    """Check and apply the patch on a copy of the tracked files of the commit HEAD of root in folder/tree
    (copy_tracked), leave the settings files out of the copy (leave_out_settings), then run the tests of the change
    (change_tests) and the tests required of its finding (run_tests) there. The patch applies before the settings files
    leave the copy, so a patch of a settings file passes the check, and the tests do not read its values. part: the
    files of the patch that the command applies; it then runs the named tests only. A partial application
    always checks the whole patch first. With precheck=False, the full application validates the patch as it
    applies it. named_first: the named tests run alone first, and the other tests of the change run only when each named
    test passes. The copy leaves the working tree of root unchanged. The command removes the copy after the trial. Result:
    check (true or false), check_output, test_result (null when the patch fails)."""
    try:
        folder = loop_custody.local_path(root, folder)
        tree = loop_custody.local_path(root, folder / 'tree')
        for name in ('trial.index', 'tests.txt'):
            loop_custody.local_path(root, folder / name)
    except ValueError as error:
        return dict(check=False, check_output=str(error), test_result=None)
    if tree.exists():
        shutil.rmtree(tree)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        copy_tracked(root, tree)
        commands = [['--check']] if precheck or part is not None else []
        if part is None or part:
            commands.append([f'--include={name}' for name in part or ()])
        for options in commands:
            made = git(tree, 'apply', *options, str(Path(patch).resolve()))
            if made.returncode != 0:
                return dict(check=False, check_output=made.stderr.strip(), test_result=None)
        leave_out_settings(tree)
        ids = change_tests(tree, files, tests) if part is None else list(tests)
        start = time.monotonic()
        if named_first and set(ids) != set(tests):
            result = run_tests(tree, list(tests), folder / 'tests.txt', required)
            if any(named_outcome(result.get('outcomes'), name) != 'passed' for name in tests):
                ids = []
        if ids:
            result = run_tests(tree, ids, folder / 'tests.txt', required)
        result['elapsed_s'] = time.monotonic() - start
        return dict(check=True, check_output='', test_result=result)
    finally:
        if tree.exists():
            shutil.rmtree(tree)


def named_outcome(outcomes, item):
    """The outcome of the named test item: a test, or the worst outcome of the tests of a class or a module."""
    names = {benchmark.LOADER_TEST.sub('', name): outcome for name, outcome in (outcomes or {}).items()}
    below = [outcome for name, outcome in names.items() if name == item or name.startswith(item + '.')]
    return min(below, key=OUTCOME_ORDER.index) if below else benchmark.test_outcome(outcomes, item)


def test_errors(text):
    """Return (kind, test, last error line, traceback) for each ERROR and each FAIL block in the output text of unittest."""
    found = []
    for block in re.split(r'(?m)^={70}$', text)[1:]:
        head, _, body = block.strip().partition('\n')
        name = re.match(r'(ERROR|FAIL): (\S+) \(([^)\s]+)', head)
        parts = re.split(r'(?m)^-{70}$', body)
        if not name or len(parts) < 2:
            continue
        # The text of a fixture or of a module without an import holds no complete name: setUpClass (M.C), M (unittest.loader._FailedTest.M).
        test = name[3] if name[3].endswith('.' + name[2]) else f'{name[3]}.{name[2]}'
        error = next((line for line in reversed(parts[1].splitlines()) if re.match(r'[A-Za-z_][\w.]*(?::|$)', line)), head)
        found.append((name[1], test, error, parts[1]))
    return found


def error_text(result, name):
    """The error lines of the test name in the output of a result of run_tests, one for each failed subtest with another error,
    or a statement that the output holds none. An error in setUpClass or setUpModule stops the test and counts for it."""
    text = Path(result['output']).read_text(encoding='utf-8', errors='replace')
    return ' | '.join(dict.fromkeys(error if test == name else f'{test}: {error}' for _, test, error, _ in test_errors(text)
                                    if test == name or re.fullmatch(r'(.+)\.setUp(?:Class|Module)', test) and name.startswith(test.rpartition('.')[0] + '.'))) or (
        f'{result["outcomes"].get(name, "no outcome")}, and the output holds no error text')


def older_failures(root, patch, files, result, folder):
    """Run the failed tests of result, the run with the complete patch, again without the patch. Return the warnings, one
    for each test that also fails there, and the cause of a refusal, or None: a test that the patch breaks, or a run that
    gave no outcome. A test that the unchanged project does not hold proves no older failure."""
    failed = [name for name, outcome in (result.get('outcomes') or {}).items() if outcome in FAILED_OUTCOMES]
    if not failed or result['returncode'] != 1:     # unittest ends with 1 after a failed test. Another code names another fault.
        return [], result['reason']
    ids = list(dict.fromkeys(benchmark.test_scope(name) or name for name in failed))
    tried = trial(root, patch, files, ids, folder, part=[])
    earlier = tried['test_result'] or {}
    if earlier.get('outcomes') is None:
        return [], (f'{result["reason"]}; the run of {", ".join(failed)} without the patch gave no outcome: '
                    f'{earlier.get("reason") or tried["check_output"]}')
    warnings, broken = [], []
    for name in failed:
        outcome = earlier['outcomes'].get(name)
        before = error_text(earlier, name) if outcome in FAILED_OUTCOMES else None
        if before is None or benchmark.LOADER_TEST.match(name) and f"No module named '{benchmark.test_scope(name)}'" in before:
            broken.append(f'{name}: {outcome or "absent"} without the patch, {error_text(result, name)}')
        else:
            warnings.append(dict(test=name, reason='this test fails with the patch and without it, so the patch did not break it',
                                 without_patch=before, with_patch=error_text(result, name)))
    return warnings, f'the patch breaks {len(broken)} tests that pass or do not exist without it: {"; ".join(broken)}' if broken else None


def change_failures(root, patch, files, tests, result, folder):
    """Judge result, the run of the tests of a change with the complete patch. Return the warnings for the older failures
    (older_failures) and the cause of a refusal, or None. The test of the finding and each test of tests have to pass. Another
    test can hold an older failure, also in a module or a class that tests names."""
    if result['passed']:
        return [], None
    outcomes = result.get('outcomes') or {}

    def group(name):
        """True for a module or a class: the outcomes hold a test below it, or the error of its import."""
        names = {benchmark.LOADER_TEST.sub('', key): key for key in outcomes}
        return names.get(name, name) != name or any(key.startswith(name + '.') for key in names)

    named = [benchmark.test_outcome(outcomes, name) for name in tests if not group(name)]
    needed = {*named, *(result.get('finding_test') or {}).values()}
    if not result.get('passed_count') or needed & {*FAILED_OUTCOMES, 'did not run'}:
        return [], result['reason']
    return older_failures(root, patch, files, result, folder)


DID_NOT_RUN = 'Other tests of the changed files: did not run.'      # the last line of a DreamOn commit


def replay(root, patch, files, tests, folder):
    """Run the tests of a change two times on a copy of HEAD (trial): with the test files of the patch only, then with
    the complete patch. When another test than the named ones fails with the patch, run this test again without the patch
    (older_failures). In the second run the named tests run alone first, so a patch that does not correct them ends there.
    Result: before and after (test to outcome), patch_sha256, test_result (the second run), warnings (the
    tests that fail with and without the patch) and cause: None when a named test fails before the change, each named test
    passes after it and the patch breaks no other test, else the absent proof. A trial of DreamOn makes no copy (correct_in_place)."""
    part = [name for name in files if any(covers(place, name) for place in TEST_FOLDERS)]
    runs, cause, warnings = [], None, []
    for number, options in enumerate((dict(part=part), dict(precheck=False, named_first=True))):
        tried = trial(root, patch, files, tests, Path(folder) / ('before', 'after')[number], **options)
        result = tried['test_result'] or {}
        runs.append(result)
        if not tried['check']:
            cause = f'git apply on a copy: {tried["check_output"]}'
        elif result.get('outcomes') is None:
            cause = result['reason']
        if cause:
            break
    before, after = ({name: named_outcome(run.get('outcomes'), name) for name in tests} for run in [*runs, {}][:2])
    if cause is None:
        cause = no_failure_before(before) or no_pass_after(after, runs[1])
        if cause is None and not runs[1]['passed']:
            warnings, cause = older_failures(root, patch, files, runs[1], Path(folder) / 'without')
    return dict(before=before, after=after, patch_sha256=sha256(patch), cause=cause, warnings=warnings,
                test_result=runs[1] if len(runs) > 1 else None)


def no_failure_before(before):
    """The cause of a refusal when no named test fails before the change, else None."""
    if {'failure', 'error'} & set(before.values()):
        return None
    text = ', '.join(f'{name}: {outcome}' for name, outcome in before.items())
    return f'no named test fails before the change, so no test shows the cause ({text})'


def no_pass_after(after, result):
    """The cause of a refusal when a named test does not pass after the change, with its error, else None."""
    absent = [f'{name}: {outcome}' + (f', {error_text(result, name)}' if outcome in FAILED_OUTCOMES else '')
              for name, outcome in after.items() if outcome != 'passed']
    return f'a named test does not pass after the change ({", ".join(absent)})' if absent else None


def tests_only(files):
    return all(any(covers(place, name) for place in TEST_FOLDERS) for name in files)


OPEN_PATCH = '.open'       # beside P-K.patch: the files of the project that a trial in place wrote


def content_id(root, name, revision=None):
    """The object ID of the content of the file name in the working tree of root, or in the commit revision. Empty without the file."""
    if revision:
        return git(root, 'rev-parse', '--verify', '-q', f'{revision}:{name}').stdout.strip()
    return git(root, 'hash-object', '--', name).stdout.strip() if (Path(root) / name).is_file() else ''


def foreign_changes(root, patch, files):
    """The files whose content differs from HEAD with the patch: another writer changed them after the write of the patch."""
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(folder) / 'index'))
        for args in (['read-tree', 'HEAD'], ['apply', '--cached', str(Path(patch).resolve())], ['ls-files', '-s', '-z', '--', *files]):
            done = subprocess.run(['git', '-C', str(root), '--literal-pathspecs', *args], env=env, capture_output=True, text=True)
            if done.returncode != 0:
                raise ValueError(f'the patch does not fit HEAD: {done.stderr.strip()}')
    wanted = {name: meta.split()[1] for meta, _, name in (row.partition('\t') for row in done.stdout.split('\0') if row)}
    return [name for name in files if content_id(root, name) != wanted.get(name, '')]


def holds_patch(root, patch, name, revision):
    """True when the file name of the commit revision holds the patch or a part of it: the reverse of a hunk fits there."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        before = commit_service.git(root, 'cat-file', 'blob', f'{revision}:{name}') if content_id(root, name, revision) else None
        if before is not None:
            path.write_bytes(before)
        # The ceiling keeps Git from a repository above a temporary folder.
        subprocess.run(['git', 'apply', '--reverse', '--reject', f'--include={name}', str(Path(patch).resolve())], cwd=folder,
                       env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(Path(folder).resolve().parent)), capture_output=True)
        return (path.read_bytes() if path.is_file() else None) != before


def commit_with_patch(root, patch, name, head):
    """The first commit after head that holds the patch or a part of it in the file name, when HEAD holds it too, else None."""
    if content_id(root, name, 'HEAD') == content_id(root, name, head) or not holds_patch(root, patch, name, 'HEAD'):
        return None
    commits = git(root, '--literal-pathspecs', 'rev-list', '--reverse', f'{head}..HEAD', '--', name).stdout.split()
    return next((commit for commit in commits if holds_patch(root, patch, name, commit)), None) or head_commit(root)


def own_commit(root, commit, head, message):
    """True when commit is the correction with this message that DreamOn made on head, after its proof."""
    return (git(root, 'rev-parse', '--verify', '-q', f'{commit}^').stdout.strip() == head
            and commit_service.same_message(git(root, 'show', '-s', '--format=%B', commit).stdout.rstrip('\n'), message))


def take_back(root, patch, files, head=None, message=None):
    """Take the patch back from each of the files, one after the other (git apply --reverse). A file with the content of HEAD
    stays as it is, and so does each other change in a file. With head, the commit at the start of the trial: a file stays as it is
    too when a later commit holds the patch, and the result names it unless this commit is the correction itself (own_commit).
    Result: file to reason, for each file in which this function did not take the patch back."""
    left, patch = {}, str(Path(patch).resolve())
    with COMMIT_LOCK:
        for name in files:
            if head and (commit := commit_with_patch(root, patch, name, head)):
                if not own_commit(root, commit, head, message):
                    left[name] = (f'the commit {commit[:12]} holds this patch or a part of it, and this trial did not prove the patch. '
                                  'DreamOn leaves the commit and the file as they are')
                continue
            if content_id(root, name) == content_id(root, name, 'HEAD'):
                continue
            made = git(root, 'apply', '--reverse', f'--include={name}', patch)
            # A patch that still fits forward never reached this file. Its change belongs to another writer.
            if made.returncode != 0 and git(root, 'apply', '--check', f'--include={name}', patch).returncode != 0:
                left[name] = made.stderr.strip()
    return left


def take_back_record(root, record):
    """End the trial of a process that ended in the middle: take its patch back from the files that its record names, then delete the
    record. Result: (files, left) with left of take_back. The record stays while a file or HEAD holds a part of the patch without a proof."""
    kept, patch = read_json(record, 'record of an open patch'), record.with_name(record.name.removesuffix(OPEN_PATCH) + '.patch')
    if not patch.is_file() or sha256(patch) != kept['patch_sha256']:
        left = {name: f'the patch {patch.name} of its trial is absent or changed' for name in kept['files']
                if content_id(root, name) != content_id(root, name, 'HEAD')}
    else:
        left = take_back(root, patch, kept['files'], kept.get('head'), kept.get('message'))
    if not left:
        record.unlink()
    return kept['files'], left


def trial_in_place(root, patch, files, tests, folder, message=None):
    """Run the tests of a change two times in the files of root: with the test files of the patch only, then with the complete
    patch. A patch of test files only runs first against the unchanged files. A record beside the patch (OPEN_PATCH) names the files before each write,
    the commit at the start and the message of the correction. The patch stays in the files; correct_in_place commits it or takes it back. Result: as replay."""
    runs, cause, written, record, head = [], None, [], Path(patch).with_suffix(OPEN_PATCH), head_commit(root)
    part = [] if tests_only(files) else [name for name in files if any(covers(place, name) for place in TEST_FOLDERS)]
    named, failure_code = {}, None
    for step, names in (('before', part), ('after', [name for name in files if name not in part])):
        if names:
            written += names
            write_json(record, dict(patch_sha256=sha256(patch), files=written, head=head, message=message))
            made = git(root, 'apply', *(f'--include={name}' for name in names), str(Path(patch).resolve()))
            if made.returncode != 0:
                cause = f'git apply: {made.stderr.strip()}'
                failure_code = 'invalid_patch'
                break
        (Path(folder) / step).mkdir(parents=True, exist_ok=True)
        start = time.monotonic()
        result = run_tests(root, list(tests), Path(folder) / step / 'tests.txt', in_place=True)
        result['elapsed_s'] = time.monotonic() - start
        runs.append(result)
        named[step] = {name: named_outcome(result.get('outcomes'), name) for name in tests}
        if result.get('outcomes') is None:
            cause = result['reason']
            failure_code = result.get('failure_code', 'test_outcome_unavailable')
        else:
            cause = no_failure_before(named[step]) if step == 'before' else no_pass_after(named[step], result)
            if cause:
                failure_code = 'baseline_passed' if step == 'before' else 'correction_test_failed'
        if cause:
            break
    return dict(before=named.get('before', {}), after=named.get('after', {}), patch_sha256=sha256(patch), cause=cause, warnings=[],
                failure_code=failure_code, operation=f'sandbox_{step}',
                test_result=runs[1] if len(runs) > 1 else None)


def correct_in_place(root, patch, files, tests, folder, message, *, before_effect, warn=commit_service.show_warnings):
    """The correction of DreamOn, without a copy: prove the patch in the files of root (trial_in_place), then commit only these files.
    before_effect gets the proof before the commit. A file with an open change of another writer ends the correction before the
    first write. Each other end without a commit takes back this patch only (take_back). Result: the commit. ValueError with the cause."""
    with COMMIT_LOCK:
        if error := dirty_error(root, files):
            raise ProofFailure(f'{commit_service.OPEN_CHANGE}: {error}', 'open_change', 'affected_files')
        check = git(root, 'apply', '--check', str(Path(patch).resolve()))
        if check.returncode != 0:
            raise ValueError(f'git apply --check: {check.stderr.strip()}')
        record = Path(patch).with_suffix(OPEN_PATCH)
        try:
            proof = trial_in_place(root, patch, files, tests, folder, message)
            if proof['cause']:
                raise ProofFailure(proof['cause'], proof['failure_code'], proof['operation'],
                                   completed={name: proof[name] for name in ('before', 'after')})
            if names := foreign_changes(root, patch, files):
                raise ProofFailure(f'{commit_service.OPEN_CHANGE}: it entered {", ".join(names)} during the trial',
                                   'open_change', 'affected_files')
            before_effect(proof)
            if tests_only(files):
                warn([dict(file=name, reason='the patch changes tests only, so it proves no change of a program') for name in files])
            commit = commit_change(root, files, message, warn)
        except BaseException as error:
            if record.is_file():
                _, left = take_back_record(root, record)
                if left:
                    reason = f'{error}; DreamOn did not take the patch back in ' + '; '.join(
                        f'{name}: {text}' for name, text in left.items())
                    raise ProofFailure(reason, 'rollback_incomplete', 'restore_trial', completed={'files_left': left}) from error
            raise
        record.unlink(missing_ok=True)
        return commit


def commit_change(root, files, message, warn=commit_service.show_warnings):
    """Commit the explicit approved paths through the shared Git service. warn gets the rows of its warnings."""
    errors = path_errors(files)
    if errors:
        raise ValueError('; '.join(errors))
    with COMMIT_LOCK:
        return commit_service.commit_paths(root, files, message, warn=warn)

def dirty_error(root, files):
    """The refusal text when the working tree or the index of root holds uncommitted changes of the files, else
    None."""
    dirty = git(root, '--literal-pathspecs', 'status', '--porcelain', '--', *files)
    if dirty.returncode != 0 or dirty.stdout.strip():
        return (f'the working tree holds uncommitted changes of the files of the change: '
                f'{dirty.stdout.strip() or dirty.stderr.strip()}')
    return None


def revert_patch(root, patch, files):
    """Unstage the files (git reset) and reverse the patch on the working tree of root (git apply --reverse). Result:
    the error text of a failed git command, or None."""
    errors = []
    reset = git(root, '--literal-pathspecs', 'reset', '-q', '--', *files)
    if reset.returncode != 0:
        errors.append(f'git reset: {reset.stderr.strip()}')
    reverse = git(root, 'apply', '--reverse', str(Path(patch).resolve()))
    if reverse.returncode != 0:
        errors.append(f'git apply --reverse: {reverse.stderr.strip()}')
    return '; '.join(errors) or None


def apply_to_repo(root, patch, files, message, *, warn=commit_service.show_warnings):
    """Under COMMIT_LOCK: refuse a file of the patch with uncommitted changes (dirty_error), check the patch with git
    apply --check, apply it to the working tree of root and commit the files (commit_change). Result: the commit.
    ValueError with the cause; a failed check applies nothing; a failed commit reverses the patch (revert_patch)."""
    with COMMIT_LOCK:
        error = dirty_error(root, files)
        if error:
            raise ValueError(error)
        check = git(root, 'apply', '--check', str(Path(patch).resolve()))
        if check.returncode != 0:
            raise ValueError(f'git apply --check: {check.stderr.strip()}')
        made = git(root, 'apply', str(Path(patch).resolve()))
        if made.returncode != 0:
            raise ValueError(f'git apply: {made.stderr.strip()}')
        try:
            return commit_change(root, files, message, warn)
        except ValueError as error:
            reverted = revert_patch(root, patch, files)
            if reverted:
                raise ValueError(f'{error}; the reverse of the patch failed: {reverted}') from error
            raise ValueError(f'{error}; the command reversed the patch') from error


def undo_interrupted_apply(root, patch, files):
    """Resume of a change with the status applying whose commit is missing: when the files hold uncommitted changes
    and git apply --reverse --check of the patch passes, unstage the files and reverse the patch, so that the change
    starts again from the state before the apply. Result: true when the command reversed the patch."""
    with COMMIT_LOCK:
        if not dirty_error(root, files):
            return False
        if git(root, 'apply', '--reverse', '--check', str(Path(patch).resolve())).returncode != 0:
            return False
        error = revert_patch(root, patch, files)
        if error:
            raise ValueError(f'resume of an interrupted apply: {error}')
        return True


def message_parts(files, reason):
    """The scope and the title of the commit message of a change: the scope is the first part of the first file (kb
    without file), the title is the first line of the reason without its final full stop."""
    scope = Path(files[0]).parts[0].split('.')[0] if files else 'kb'
    title = ((reason or '').strip().splitlines() or [''])[0].strip().rstrip('.')
    return scope, title


def commit_message(iteration, files, reason, round_number=None):
    """The commit message of an earlier version, only to find its commits (public_change_message writes the present one).
    TYPE(SCOPE): CHANGE of a change: type fix, the scope and the title of message_parts and the
    iteration, or the round of a proposal of a round check that names no iteration."""
    scope, title = message_parts(files, reason)
    origin = f'round {round_number}' if iteration is None and round_number is not None else f'iteration {iteration}'
    return f'fix({scope}): {origin}, {title}'


def _public_change_fields(reverting):
    return dict(effect='Restore the previously committed file content.' if reverting else '',
                verification='' if reverting else 'The selected change passed its scoped test before application.')


def public_change_message(*, reverting=False, files=None):
    """Describe approved components. The no-file compatibility form is for recovery only."""
    if files is None:
        return legacy_public_change_message(reverting=reverting)
    return commit_service.file_change_message(
        'revert' if reverting else 'fix', files, 'restore' if reverting else 'correct',
        **_public_change_fields(reverting))


def legacy_public_change_message(*, reverting=False, files=None):
    """Reconstruct earlier receipt messages for exact recovery only."""
    if files is None:
        return ('revert(kb): withdraw an improvement after verification' if reverting else
                'fix(kb): apply a verified improvement')
    return commit_service.legacy_file_change_message(
        'revert' if reverting else 'fix', files, 'restore' if reverting else 'correct',
        **_public_change_fields(reverting))


def files_left_out(root, commit, files):
    """The files of a patch that its commit leaves out: a .gitignore names a new file, or the patch changes the part HUMAN
    of a file. None when the files of the commit differ from the files of the patch in another way."""
    held, out = set(commit_files(root, commit)), sorted(set(files) - set(commit_files(root, commit)))
    known = {*commit_service.left_out(root, out, f'{commit}^'), *commit_service.human_left_out(root, commit, out)} if out else set()
    return None if held - set(files) or known != set(out) else out


def commit_of_patch(root, patch, files, subject, tag, excluded=()):
    """The commit of the range TAG..HEAD (HEAD without tag) that holds the change of the file patch, else None: its
    subject equals subject, its files equal files without the files that it leaves out (files_left_out), no other record names it (excluded), and the patch on the tree of its
    parent gives the tree of the commit. A later commit of another writer and an equal subject change no result."""
    subject = subject.splitlines()[0]
    log = git(root, 'log', '--format=%H %s', f'{tag}..HEAD' if tag else 'HEAD')
    if log.returncode != 0:
        raise ValueError(f'git log: {log.stderr.strip()}')
    for line in log.stdout.splitlines():
        commit, _, text = line.partition(' ')
        if text != subject or commit in excluded or (ignored := files_left_out(root, commit, files)) is None:
            continue
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(folder) / 'index'))
            for args in (['read-tree', f'{commit}^'], ['apply', '--cached', str(Path(patch).resolve())],
                         *([['--literal-pathspecs', 'reset', '-q', f'{commit}^', '--', *ignored]] if ignored else []), ['write-tree']):
                done = subprocess.run(['git', '-C', str(root), *args], env=env, capture_output=True, text=True)
                if done.returncode != 0:
                    break
        if done.returncode == 0 and done.stdout.strip() == git(root, 'rev-parse', f'{commit}^{{tree}}').stdout.strip():
            return commit
    return None


def change_errors(change):
    """The refusal texts of a change file of the agents (CHANGE_KEYS)."""
    if not isinstance(change, dict):
        return ['the change file holds no JSON object']
    errors = [f'key {key} missing' for key in CHANGE_KEYS if key not in change]
    if errors:
        return errors
    if change['patch'] is not None and (not isinstance(change['patch'], str) or not change['patch']):
        errors.append('patch is no path text and no null')
    if not isinstance(change['tests'], list) or not all(isinstance(item, str) and item for item in change['tests']):
        errors.append('tests is no list of test identifiers')
    if not isinstance(change['reason'], str) or not change['reason'].strip():
        errors.append('reason is no text')
    if not isinstance(change['evidence'], list):
        errors.append('evidence is no list')
    if not isinstance(change['finding'], list):
        errors.append('finding is no list of finding keys')
    if not isinstance(change['cause'], str) or not change['cause'].strip():
        errors.append('cause is no text')
    return errors


def kb_folders(root):
    """The folders of the files kb.json that Git tracks or does not ignore (git ls-files -co --exclude-standard), as
    paths relative to root, sorted. Code skips a file kb.json under a folder of KB_SCOPE_FOLDERS (tests/, src/,
    sources/): these folders hold the files of a knowledge base, never its folder. An empty list when git ls-files
    fails."""
    listed = git(root, 'ls-files', '-co', '--exclude-standard')
    if listed.returncode != 0:
        return []
    return sorted({str(Path(name).parent.as_posix()) for name in listed.stdout.splitlines()
                   if Path(name).name == 'kb.json' and Path(name).parent.name
                   and Path(name).parts[0] not in KB_SCOPE_FOLDERS})


def path_scope(root, file, folders=None):
    """The folder name NAME of a knowledge base when the file lies in its folder (kb_folders) or in tests/NAME/,
    src/NAME/ or sources/NAME/; else None. folders: the result of kb_folders, else code reads it."""
    folders = kb_folders(root) if folders is None else folders
    parts = Path(file).parts
    found = None
    for folder in folders:
        own = Path(folder).parts
        name = own[-1]
        if (parts[:len(own)] == own and len(parts) > len(own)) or (
                len(parts) > 2 and parts[0] in KB_SCOPE_FOLDERS and parts[1] == name):
            if found is None or len(own) > len(Path(found[0]).parts):
                found = (folder, name)
    return found[1] if found else None


def patch_scope(root, files):
    """The scope of a change with the files files: ('kb', NAME) when path_scope gives the same NAME for each file,
    else ('generic', None)."""
    folders = kb_folders(root)
    names = {path_scope(root, name, folders) for name in files}
    if files and len(names) == 1 and None not in names:
        return 'kb', names.pop()
    return 'generic', None


def same_cause(line, key):
    """True when the finding line line has the same cause as the finding key key: the same check name for a key with
    a cause of CHECK_CAUSES, else the same check name and the same item. An issue of the project log needs the same item."""
    if line.get('check') != key.get('check'):
        return False
    return (key.get('cause') in CHECK_CAUSES and key.get('check') != LOG_CHECK) or pair_key(line.get('check'), line.get('item')) == pair_key(
        key.get('check'), key.get('item'))


def generic_evidence(finding_keys, findings_files):
    """The evidence of a generic change: the lines of the files findings_files with the status not fixed or reopened, and
    the lines of the finding keys with each status, that have the same cause as a finding key (same_cause). Result:
    (the lines, the sorted union of their targets)."""
    own = {finding_key(key.get('kb'), key.get('check'), key.get('item')) for key in finding_keys}
    lines = []
    for path in findings_files:
        for line in read_findings(path):
            if line.get('status') not in OPEN_STATUSES and finding_key(
                    line.get('kb'), line.get('check'), line.get('item')) not in own:
                continue
            if any(same_cause(line, key) for key in finding_keys) and line not in lines:
                lines.append(line)
    targets = sorted({name for line in lines for name in line.get('targets') or []})
    return lines, targets


def occurrences(lines):
    """The highest count of occurrences of the evidence lines: issues of the project log that no change closed."""
    return max((line['occurrences'] for line in lines if line.get('check') == LOG_CHECK
                and line.get('status') in OPEN_STATUSES and positive_int(line.get('occurrences'))), default=0)


def one_issue_error(items):
    """The refusal of a change that names several issues of the project log, or None. Its test proves one of them only."""
    items = list(dict.fromkeys(map(repr, items)))
    if len(items) < 2:
        return None
    return (f'one change takes one issue, and this one names {len(items)}: {", ".join(items)}. For issues with '
            f'one cause, append an entry with same_cause_as to the log, and findings joins them')


def scope_check(root, files, finding_keys, findings_files):
    """The scope of the change with the files files (patch_scope; code never takes a stored scope) and its errors.
    Scope generic: an error when no finding key exists or when the evidence (generic_evidence) holds fewer than
    MIN_GENERIC_TARGETS targets and fewer than MIN_OCCURRENCES occurrences of one issue of the project log. Scope kb: an error when a finding key names another knowledge base than NAME. Result:
    dict(scope, kb, targets, occurrences, lines, errors)."""
    scope, name = patch_scope(root, files)
    lines, targets = generic_evidence(finding_keys, findings_files) if finding_keys else ([], [])
    errors, count = [], occurrences(lines)
    if scope == 'generic':
        found = ', '.join(targets) or 'no target'
        if not finding_keys:
            errors.append(f'scope generic: the change names no finding key (targets found: {found}): the key '
                          f'finding_keys is empty. An entry of this key holds kb, check, item and cause of a line of a '
                          f'findings file; {GENERIC_RULE}')
        elif len(targets) < MIN_GENERIC_TARGETS and count < MIN_OCCURRENCES:
            seen = f' and the count {count} of occurrences' if count else ''
            errors.append(f'scope generic: code found the targets {found}{seen}; {GENERIC_RULE}')
    else:
        other = sorted({str(key.get('kb')) for key in finding_keys
                        if not key.get('kb') or Path(str(key['kb'])).name != name})
        if other:
            errors.append(f'scope kb {name}: the finding keys name another knowledge base: {", ".join(other)}; a '
                          f'change in the folders of a knowledge base serves only the findings of that knowledge base')
    return dict(scope=scope, kb=name, targets=targets, occurrences=count, lines=lines, errors=errors)


def scope_errors(root, files, finding_keys, findings_files):
    """The error texts of scope_check."""
    return scope_check(root, files, finding_keys, findings_files)['errors']


def finding_keys_of(context, check, item, cause=None):
    """The finding keys of the finding of a brief: one object with kb (the key kb of the iteration entry), check, item
    and cause. Without cause, code takes the cause of the line of DIR/findings.jsonl."""
    kb = (context.get('entry') or {}).get('kb')
    if cause is None:
        line = next((line for line in read_findings(Path(context['out']) / 'findings.jsonl')
                     if finding_key(line['kb'], line['check'], line['item']) == finding_key(kb, check, item)), None)
        cause = line['cause'] if line else None
    return [dict(kb=kb, check=check, item=item, cause=cause)]


def set_cause_text(out, kb, check, item, text):
    """Write the cause text of a change file into the key cause_text of the line of the finding in
    DIR/findings.jsonl. Result: true when the line exists."""
    path = Path(out) / 'findings.jsonl'
    lines = read_findings(path)
    line = next((line for line in lines
                 if finding_key(line['kb'], line['check'], line['item']) == finding_key(kb, check, item)), None)
    if line is None:
        return False
    line['cause_text'] = text
    write_jsonl(path, lines)
    return True


def write_proposal(folder, number, iteration, change, files, patch_text, test_result, root, target_name,
                   finding_keys, **more):
    """Write DIR/iteration-N/proposals/P-K.json and P-K.patch. Code writes the keys scope and kb from the files of the
    patch (patch_scope), target_name, finding_keys and cause (the key cause of the change file). more: further keys. Result: the path of
    P-K.json."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    patch = folder / f'P-{number}.patch'
    patch.write_text(patch_text, encoding='utf-8')
    scope, name = patch_scope(root, files)
    proposal = dict(proposal_id=f'P-{number}', iteration=iteration, finding=change['finding'], files=files,
                    patch=str(patch), tests=change['tests'], test_result=test_result, reason=change['reason'],
                    evidence=change['evidence'], scope=scope, kb=name, target_name=target_name,
                    finding_keys=finding_keys, cause=change.get('cause'), **more)
    write_json(folder / f'P-{number}.json', proposal)
    return folder / f'P-{number}.json'


def process_change(context, number, finding, target_files):
    """The result of the change file K.json of the agents of finding number K (module text, step builder-change):
    status applied, proposal, no change or failed. The command writes the result into changes/K.result.json; a resume
    returns a result with another status than applying."""
    root, folder, iteration = context['root'], context['folder'], context['iteration']
    change_file = folder / 'changes' / f'{number}.json'
    result_file = folder / 'changes' / f'{number}.result.json'
    earlier = json.loads(result_file.read_text(encoding='utf-8')) if result_file.is_file() else None
    if earlier and earlier.get('status') != 'applying':
        return earlier
    result = dict(number=number, finding=dict(check=finding['check'], item=finding['item']), change=str(change_file),
                  status=None, files=[], commit=None, proposal=None, test_result=None, kept_as_proposal=[])

    def failed(cause):
        result.update(status='failed', cause=cause)
        append_review(review_file(context), f'Step builder-change: change {number} failed',
                      f'Iteration {iteration}, finding `{finding["check"]}` `{json.dumps(finding["item"])}`: {cause}. '
                      f'File: `{change_file}`.')
        write_json(result_file, result)
        return result

    try:
        change = json.loads(change_file.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        return failed(f'the change file holds no JSON ({error})')
    errors = change_errors(change)
    if errors:
        return failed('; '.join(errors))
    result['reason'] = change['reason']
    set_cause_text(context['out'], context['entry']['kb'], finding['check'], finding['item'], change['cause'])
    if change['patch'] is None:
        result['status'] = 'no change'
        write_json(result_file, result)
        return result
    try:
        patch = loop_custody.sibling_patch(root, change_file, change['patch'])
    except ValueError as error:
        return failed(str(error))
    try:
        patch_text = patch.read_text(encoding='utf-8')
    except OSError as error:
        return failed(f'no patch file {patch} ({error})')
    parsed = parse_patch(patch_text)
    files = parsed['files']
    result['files'] = files
    result['actual_size'] = patch_size(parsed)
    if not files:
        return failed(f'the patch {patch} names no file')
    errors = path_errors(files) or loop_custody.patch_file_errors(root, patch, files)
    if errors:
        return failed('; '.join(errors))
    message = public_change_message(files=files)
    if earlier and earlier.get('status') == 'applying':
        others = {(stored_value(path) or {}).get('commit') for path in result_file.parent.glob('*.result.json')
                  if path != result_file}
        tag = (context['outputs'].get('start') or {}).get('tag')
        earlier_subject = earlier.get('message') or commit_message(iteration, files, change['reason'])
        commit = commit_of_patch(root, patch, files, earlier_subject, tag, others)
        if commit:
            result.update(earlier, status='applied', commit=commit)
            write_json(result_file, result)
            return result
        if undo_interrupted_apply(root, patch, files):
            result['resumed'] = 'the command reversed the patch of an interrupted apply'
    keep = []
    if not context['apply_changes']:
        keep.append('apply_changes is false')
    outside = [name for name in files if not any(covers(path, name) for path in target_files)]
    if outside:
        keep.append(f'the files {", ".join(outside)} lie outside the targets of kind files')
    keys = finding_keys_of(context, finding['check'], finding['item'], finding.get('cause'))
    if context['apply_changes']:
        keep += scope_errors(root, files, keys, [Path(context['out']) / 'findings.jsonl'])
    keep += schema_reasons(parsed)
    if not keep:
        dirty = dirty_error(root, files)
        if dirty:
            keep.append(dirty)
    trials = folder / 'trials' / str(number)
    tried = trial(root, patch, files, change['tests'], trials, test_items(keys))
    if not tried['check']:
        return failed(f'git apply --check of {patch} failed on a copy of the tracked files: {tried["check_output"]}')
    result['test_result'] = tried['test_result']
    warnings, cause = change_failures(root, patch, files, change['tests'], tried['test_result'], trials / 'without')
    if warnings:
        result['warnings'] = warnings
        append_review(review_file(context), f'Step builder-change: older failures of change {number}', ' '.join(
            f'{row["test"]}: {row["reason"]}. Without the patch: {row["without_patch"]}. With the patch: {row["with_patch"]}.'
            for row in warnings))
    if cause:
        keep.append(cause)
        append_review(review_file(context), f'Step builder-change: tests of change {number}',
                      f'Iteration {iteration}, finding `{finding["check"]}`: {cause}. The change stays a proposal. '
                      f'File: `{patch}`.')
    if not keep:
        write_json(result_file, dict(result, status='applying', message=message))
        try:
            warnings = []
            result.update(status='applied', commit=apply_to_repo(root, patch, files, message, warn=warnings.extend), message=message,
                          **({'warnings': result.get('warnings', []) + warnings} if warnings else {}))
        except ValueError as error:
            keep.append(str(error))
            append_review(review_file(context), f'Step builder-change: apply of change {number}',
                          f'Iteration {iteration}: {error}. The change stays a proposal. File: `{patch}`.')
    if keep:
        proposal = write_proposal(Path(context['out']) / f'iteration-{iteration}' / 'proposals', number, iteration,
                                  change, files, patch_text, tried['test_result'], root,
                                  context.get('target_name') or target_name_of(context['entry']), keys)
        result.update(status='proposal', proposal=str(proposal), kept_as_proposal=keep)
    write_json(result_file, result)
    return result


def finish_builder_tasks(path, changes):
    """Set the result of each task builder-change.K of the file path from the change K of changes (its status), the
    actual size and the task size from the changed lines of its patch (patch_size), and the seconds from started to the
    time of the change file."""
    by_id = {f'builder-change.{change["number"]}': change for change in changes}
    lines = read_jsonl(path)
    for task in lines:
        change = by_id.get(task['task_id'])
        if change is None:
            continue
        task['result'] = change['status']
        if change.get('actual_size'):
            task.update(actual_size=change['actual_size'], task_size=task_size(change['actual_size']['changed lines']),
                        origin='runtime')
        done = paths.local(task['done_file']) if task.get('done_file') else None
        if done is not None and done.is_file():
            end = datetime.fromtimestamp(done.stat().st_mtime, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            task['seconds'] = seconds_between(task.get('started'), end)
    write_jsonl(path, lines)
    return lines


def commit_tasks(changes, config):
    """One task of the level 1 per commit of an applied change of changes: task_id builder-change.K.commit, kind commit,
    size 1, the actual size from the files of the change, origin code, result done."""
    return [dict(task_id=f'builder-change.{change["number"]}.commit', kind='commit', difficulty_level=1, task_size=1,
                 actual_size={'files': len(change.get('files') or [])}, agent=config['difficulty_levels'].get('1'),
                 origin='code', result='done', seconds=None, commit=change['commit'])
            for change in changes if change.get('commit')]


def step_builder_change(context):
    """Step builder-change (module text): the brief file of each selected finding with the cause builder, then the
    change files of the agents as applied changes or proposals."""
    folder, entry, iteration = context['folder'], context['entry'], context['iteration']
    selection = read_stored(context['outputs']['select']['selection'])
    findings = [record for record in selection['selected'] if record['cause'] == 'builder']
    target_files = [path for target in entry['target'] if target['kind'] == 'files' for path in target['paths']]
    summary = dict(iteration=iteration, kb=entry['kb'], apply_changes=context['apply_changes'],
                   target_files=target_files, changes=[])
    if not findings:
        summary['reason'] = 'no selected finding with the cause builder: the step writes no brief'
        write_json(folder / BUILDER_CHANGE_FILE, summary)
        return dict(builder_change=str(folder / BUILDER_CHANGE_FILE), applied=[], proposals=[], commits=[],
                    failed=0)
    missing = []
    (folder / 'changes').mkdir(parents=True, exist_ok=True)
    tasks = [builder_task(context, number, finding) for number, finding in enumerate(findings, 1)]
    task_errors(context, record_tasks(tasks_path(context), tasks, replace_prefix='builder-change.'))
    for number, finding in enumerate(findings, 1):
        change = folder / 'changes' / f'{number}.json'
        write_json(folder / 'briefs' / f'{number}.json', dict(
            iteration=iteration, kb=entry['kb'], number=number, finding=finding, target_files=target_files,
            target_name=context.get('target_name') or target_name_of(entry),
            apply_changes=context['apply_changes'],
            mode='apply' if context['apply_changes'] and target_files else 'proposal', rounds=ROUNDS,
            change_file=str(change), patch_file=str(folder / 'changes' / f'{number}.patch'),
            review_file=str(folder / 'changes' / f'{number}.review.md'), change_keys=CHANGE_KEYS,
            rules=['The writer agent writes the change as a unified diff relative to the repository root into '
                   'patch_file, the reviewer agent reviews it and the fixer agent fixes the review findings.',
                   'The reviewer agent writes its review findings into review_file. A writer agent that finds no '
                   'change writes change_file with patch null and ends the task.',
                   'The line of the task in tasks.jsonl names the open role (writer, reviewer or fixer), its input '
                   'files (key files) and its output files (key outputs); the next call of kb/improve.py continues '
                   'from the files that the agents wrote.',
                   'The agents change no tracked file: kb/improve.py tests the patch on a copy of the tracked files, '
                   'applies it and commits it, or writes a proposal.',
                   'The fixer agent writes change_file last, with the keys change_keys: finding (the finding keys), '
                   'patch (the path of the patch, or null for no change), tests (the test identifiers that the '
                   'change adds or changes), reason (first line: the change, for the commit message), evidence '
                   '(the files and keys that support the reason) and cause (one sentence with the file and the '
                   'behavior that cause the finding).',
                   f'A change outside the folders of one knowledge base (kb/NAME/, tests/NAME/, src/NAME/, '
                   f'sources/NAME/) has the scope generic: {GENERIC_RULE}. A finding of 1 target leads only to a '
                   f'change in the folders of its knowledge base.']))
        if not change.is_file():
            missing.append(change)
    if missing:
        raise AgentsPending(missing)
    for number, finding in enumerate(findings, 1):
        try:
            summary['changes'].append(process_change(context, number, finding, target_files))
        except Exception as error:  # a failure of one change stops no other change
            append_review(review_file(context), f'Step builder-change: change {number} failed',
                          f'Iteration {iteration}: {type(error).__name__}: {error}.')
            summary['changes'].append(dict(number=number, finding=dict(check=finding['check'], item=finding['item']),
                                           status='failed', cause=f'{type(error).__name__}: {error}'))
    write_json(folder / BUILDER_CHANGE_FILE, summary)
    changes = summary['changes']
    finish_builder_tasks(tasks_path(context), changes)
    record_tasks(tasks_path(context), commit_tasks(changes, context['run_config']))
    return dict(builder_change=str(folder / BUILDER_CHANGE_FILE),
                applied=[change['number'] for change in changes if change['status'] == 'applied'],
                proposals=[change['proposal'] for change in changes if change['status'] == 'proposal'],
                commits=[change['commit'] for change in changes if change.get('commit')],
                failed=sum(1 for change in changes if change['status'] == 'failed'))


def apply_proposal(root, path, findings=(), *, before_effect=None):
    """Command apply (module text): result (exit code, result dict). findings: the findings files of the option
    --findings. The command writes the result into P-K.apply.json beside the proposal file."""
    try:
        path = loop_custody.local_path(root, path)
    except ValueError as error:
        raise Refusal([str(error)]) from error
    out_dir(root, path.parent)
    proposal = read_json(path, 'proposal file')
    if not isinstance(proposal, dict):
        raise Refusal([f'proposal file {path}: no JSON object'])
    missing = [key for key in PROPOSAL_KEYS if key not in proposal]
    if missing:
        raise Refusal([f'proposal file {path}: key {key} missing' for key in missing])
    if not isinstance(proposal['tests'], list) or not proposal['tests']:
        raise Refusal([f'proposal file {path}: the key tests names no test'])
    try:
        patch = loop_custody.sibling_patch(root, path, proposal['patch'])
    except ValueError as error:
        raise Refusal([str(error)]) from error
    files = parse_patch(patch.read_text(encoding='utf-8'))['files']
    errors = path_errors(files) or loop_custody.patch_file_errors(root, patch, files)
    if sorted(files) != sorted(proposal['files']):
        errors.append(f'the files of the patch {files} differ from the key files {proposal["files"]}')
    keys = proposal['finding_keys']
    if not isinstance(keys, list) or not all(isinstance(key, dict) for key in keys):
        errors.append('the key finding_keys holds no list of objects')
    elif not all(isinstance(key.get('check'), str) and key['check'].strip() for key in keys):
        errors.append('the key finding_keys holds an object without check')
    elif error := one_issue_error([key.get('item') for key in keys if key['check'] == LOG_CHECK]):
        errors.append(error)
    if before_effect is None and isinstance(keys, list) and (proposal.get('journal_links') or any(
            re.fullmatch('journal-[0-9a-f]{64}', str(key.get('item'))) for key in keys if isinstance(key, dict))):
        errors.append('journal corrections require the guarded DreamOn handler')
    findings_files = [Path(name).resolve() for name in findings]
    errors += [f'no findings file {name}' for name in findings_files if not name.is_file()]
    if errors:
        raise Refusal([f'proposal file {path}: {error}' for error in errors])
    own = path.parents[2] / 'findings.jsonl'
    try:
        loop_custody.local_path(root, own)
        for suffix in ('.apply.json', '.apply.json.part', '.applied.json'):
            loop_custody.local_path(root, path.with_suffix(suffix))
    except ValueError as error:
        raise Refusal([str(error)]) from error
    if own.is_file() and own not in findings_files:
        findings_files.append(own)
    absent = []
    for name in proposal.get('findings_files') or []:
        name = paths.local(name).resolve()
        if name.is_file() and name not in findings_files:
            findings_files.append(name)
        elif not name.is_file():
            absent.append(str(name))
    scope = scope_check(root, files, keys, findings_files)
    folder = path.parent / f'{path.stem}.apply'
    result_file = path.parent / f'{path.stem}.apply.json'
    message = public_change_message(files=files)
    result = dict(proposal=str(path), patch=str(patch), files=files, status=None, commit=None, at=now(),
                  scope=scope['scope'], kb=scope['kb'], targets=scope['targets'], occurrences=scope['occurrences'],
                  findings=[str(name) for name in findings_files], absent_findings_files=absent,
                  evidence=scope['lines'])
    earlier = stored_value(result_file) if result_file.is_file() else None
    if isinstance(earlier, dict) and earlier.get('status') == 'applying':  # a stop during the apply
        if before_effect is None:
            earlier_subject = earlier.get('message') or commit_message(
                proposal['iteration'], files, proposal['reason'], proposal.get('round'))
            commit = commit_of_patch(root, patch, files, earlier_subject, None)
            if commit:
                earlier.update(status='applied', commit=commit)
                write_json(result_file, earlier)
                return 0, earlier
            undo_interrupted_apply(root, patch, files)
        elif dirty_error(root, files):
            raise Refusal(['DreamOn cannot reconcile uncommitted changes from the previous proposal receipt'])
    check = git(root, 'apply', '--check', str(patch))
    dirty = dirty_error(root, files)
    logged = any(key['check'] == LOG_CHECK for key in keys)
    if scope['errors']:
        result.update(status='refused', cause='; '.join(scope['errors'] + [
            f'the proposal names the findings file {name}, which is absent' for name in absent]))
    elif check.returncode != 0:
        result.update(status='refused', cause=f'git apply --check: {check.stderr.strip()}')
    elif dirty:
        result.update(status='refused', cause=dirty)
    elif logged and (not isinstance(proposal.get('replay'), dict)
                     or proposal['replay'].get('patch_sha256') != sha256(patch)):
        result.update(status='refused', cause='the key replay holds no test result of this patch before and after the '
                      'change; kb/engine_loop.py propose writes it')
    elif before_effect is not None:     # DreamOn
        message, warnings = message + '\n\n' + DID_NOT_RUN, []

        def proved(proof):
            result.update(test_result=proof['test_result'], replay={key: proof[key] for key in ('before', 'after')}, message=message)
            write_json(result_file, dict(result, status='applying'))
            before_effect(result)

        try:
            commit = correct_in_place(root, patch, files, proposal['tests'], folder, message, before_effect=proved, warn=warnings.extend)
            result.update(status='applied', commit=commit, **({'warnings': warnings} if warnings else {}))
        except ValueError as error:
            result.update(status='refused', cause=str(error))
    else:
        if logged:
            again = replay(root, patch, files, proposal['tests'], folder)
            result.update(test_result=again['test_result'], replay={key: again[key] for key in ('before', 'after')},
                          **({'warnings': again['warnings']} if again['warnings'] else {}))
            cause = again['cause']
        else:
            tried = trial(root, patch, files, proposal['tests'], folder, test_items(keys))
            result['test_result'] = tried['test_result']
            if not tried['check']:
                cause = f'git apply --check on a copy: {tried["check_output"]}'
            else:
                warnings, cause = change_failures(root, patch, files, proposal['tests'], tried['test_result'], folder / 'without')
                result.update({'warnings': warnings} if warnings else {})
        if cause:
            result.update(status='refused', cause=cause)
        else:
            result['message'] = message
            write_json(result_file, dict(result, status='applying'))
            try:
                warnings = []
                commit = apply_to_repo(root, patch, files, message, warn=warnings.extend)
                result.update(status='applied', commit=commit,
                              **({'warnings': result.get('warnings', []) + warnings} if warnings else {}))
            except ValueError as error:
                result.update(status='refused', cause=str(error))
    write_json(result_file, result)
    return (0 if result['status'] == 'applied' else 1), result


def main_apply(argv, root):
    parser = argparse.ArgumentParser(prog='improve.py apply', description='Check, apply, test and commit a proposal.')
    parser.add_argument('--proposal', type=Path, required=True, metavar='FILE', help='proposal file P-K.json')
    parser.add_argument('--findings', type=Path, action='append', default=[], metavar='FILE',
                        help='findings file findings.jsonl of another output folder, any count')
    parser.add_argument(NO_SANDBOX, action='store_true',
                        help='run the tests of a patch without the sandbox, with all rights of the user')
    a = parser.parse_args(argv)
    try:
        with child_context(sandbox=not a.no_sandbox):
            code, result = apply_proposal(root, argument_file(root, a.proposal),
                                          [argument_file(root, name) for name in a.findings])
    except Refusal as refusal:
        print('\n'.join(refusal.messages), file=sys.stderr)
        return 2
    if code == 0:
        print(f'{result["proposal"]}: applied, commit {result["commit"]}')
    else:
        print(f'{result["proposal"]}: nothing applied: {result["cause"]}', file=sys.stderr)
    for row in result.get('warnings', ()):
        print(f'Warning: {row["test"]}: {row["reason"]}. Without the patch: {row["without_patch"]}. With the patch: {row["with_patch"]}'
              if 'test' in row else commit_service.warning_text(row), file=sys.stderr)
    return code


def main_evidence(argv, root):
    """Command evidence (module text): one JSON line with check, item, targets, lines (the count of lines), occurrences,
    generic_allowed and reason (targets, occurrences or null)."""
    parser = argparse.ArgumentParser(prog='improve.py evidence',
                                     description='Print the targets that hold a finding with the same cause.')
    parser.add_argument('--check', required=True, metavar='NAME', help='check name of the finding')
    parser.add_argument('--item', metavar='JSON', help='item key of the finding as JSON text (cause builder)')
    parser.add_argument('--findings', type=Path, nargs='+', required=True, metavar='FILE', help='findings files')
    a = parser.parse_args(argv)
    a.findings = [argument_file(root, name) for name in a.findings]
    errors = [f'no findings file {name}' for name in a.findings if not Path(name).is_file()]
    item = None
    if a.item is not None:
        try:
            item = json.loads(a.item)
        except ValueError as error:
            errors.append(f'--item holds no JSON text ({error})')
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        return 2
    key = dict(kb=None, check=a.check, item=item, cause='content' if a.item is None else 'builder')
    lines, targets = generic_evidence([key], a.findings)
    count = occurrences(lines)
    reason = 'targets' if len(targets) >= MIN_GENERIC_TARGETS else 'occurrences' if count >= MIN_OCCURRENCES else None
    print(paths.dumps(dict(check=a.check, item=item, targets=targets, lines=len(lines), occurrences=count,
                          generic_allowed=reason is not None, reason=reason), ensure_ascii=False))
    return 0


CLOSE_FILE = 'close.json'
REPORT_FILE = 'report.json'
REPORT_TEXT = 'report.md'
# The prefix of the check names of the findings of each measure of collect_defects that is no gate check.
MEASURE_PREFIX = {'tests': 'tests', 'build_open_work': 'build'}
# The key of the key errors of measures.json that holds the error of each measure whose error has another key (measure).
MEASURE_ERROR_KEY = {'build_open_work': 'build_state', 'competency_queries': 'gate'}
# The sections of report.md and report.json in their fixed order (kb/IMPROVEMENT-LOOP.md, step report).
REPORT_SECTIONS = (('identity', 'Identity'), ('input_and_target', 'Input and target'),
                   ('measures', 'Measures before and after'),
                   ('findings', 'Findings opened, closed and reopened'),
                   ('changes_and_proposals', 'Changes and proposals'), ('failed_checks', 'Failed checks'),
                   ('missing_inputs', 'Missing inputs'), ('tasks', 'Tasks'), ('cost', 'Cost'))


def step_measure_after(context):
    """Step measure-after (module text): the measures of step measure again, with the same frozen checks, in the
    folder DIR/iteration-N/measure-after/. With the key generalization of the iteration file, the generalization check
    (generalization_check) follows the measures; its failure stops no measure and fails no step."""
    outputs = measure(context)
    if context['entry'].get('generalization'):
        try:
            check = generalization_check(context, outputs)
        except Exception as error:  # the measures of the step stay valid
            folder = Path(context['out']) / context['entry']['generalization']['out']
            cause = f'{type(error).__name__}: {error}'
            earlier = read_json_file(folder / GENERALIZATION_FILE)
            if (isinstance(earlier, dict) and earlier.get('status') == 'failed'
                    and earlier.get('iteration') == context['iteration']):
                # a failed check keeps its status: a resume goes on with the reverts and runs no benchmark again
                check = dict(earlier, errors=list(earlier.get('errors') or []) + [cause])
                title = 'Step measure-after: revert of the generalization check'
            else:
                check = dict(status=UNAVAILABLE, errors=[cause], reverted=[], file=str(folder / GENERALIZATION_FILE))
                title = 'Step measure-after: generalization check unavailable'
            write_json(folder / GENERALIZATION_FILE, check)
            append_review(review_file(context), title,
                          f'Iteration {context["iteration"]}: {cause}. File: `{check["file"]}`.')
        outputs.update(generalization=check['file'], generalization_status=check['status'],
                       reverted=[record['number'] for record in check['reverted'] if record.get('revert_commit')])
    return outputs


# Generalization check (kb/IMPROVEMENT-LOOP.md, section "Benchmark knowledge base").
GENERALIZATION_FILE = 'generalization.json'
BENCHMARK = Path(__file__).resolve().parent / 'benchmark.py'
GENERALIZATION_REASON = 'the generalization check failed'
# Exit code of kb/benchmark.py compare for a check without result (benchmark.COMPARE_NO_RESULT).
COMPARE_NO_RESULT = 3


# Move of a measure without an entry in both result files of kb/benchmark.py compare (benchmark.NOT_MEASURED).
NOT_MEASURED = 'not measured'
# Move of a measure with an entry but without a number value in both result files (benchmark.ABSENT).
ABSENT = 'absent'


def scorer_files(tree):
    """The files of the measure code in the folder tree: kb/benchmark.py and each module of kb/ that it imports,
    directly or through another module."""
    folder, found, names = Path(tree) / 'kb', [], ['benchmark']
    while names:
        path = folder / f'{names.pop()}.py'
        name = f'kb/{path.name}'
        if name in found or not path.is_file():
            continue
        found.append(name)
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                names += [alias.name.split('.')[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names.append(node.module.split('.')[0])
    return sorted(found)


def scorer_change(root, tree, before, after):
    """The files of the measure code of tree (scorer_files) that differ between the commits before and after."""
    files = scorer_files(tree)
    if not files or not before or not after:
        return []
    listed = git(root, 'diff', '--name-only', before, after, '--', *files)
    if listed.returncode != 0:
        raise ValueError(f'git diff {before} {after}: {listed.stderr.strip()}')
    return listed.stdout.split()


def scorer_text(files):
    """The review text of a change of the measure code."""
    return (f'the change touches the measure code {", ".join(files)}. The measure code of the start commit gives the '
            f'values of both sides; this check does not measure the changed measure code')


def score_side(root, folder, side, targets, scorer):
    """Score the database OUT/SIDE/kb.sqlite3 of the generalization check of one iteration with the measure code
    scorer into OUT/SIDE/score. Result: the record of run_probe_benchmark."""
    folder = Path(folder) / side
    profile = dict(name='check', targets=targets, db=str(folder / 'kb.sqlite3'), agents=False)
    index = folder / 'build' / 'spans' / 'maps' / '_index.json'
    if index.is_file():
        profile['maps'] = dict(index=str(index), source_dir=str(folder / 'build'))
    write_json(folder / PROBE_PROFILE, profile)
    return run_probe_benchmark(root, folder / PROBE_PROFILE, folder / 'score', folder / 'kb.sqlite3', scorer)


def benchmark_command(tree, targets, folder):
    """The command kb/benchmark.py run of the folder tree on the targets, with --out folder, --db folder/kb.sqlite3 and
    --no-agents: the check reads only the measures M1 to M5 that code computes, and the run starts no agent outside the
    run configuration. The file folder/kb.sqlite3 does not exist before the run: kb/benchmark.py run builds it from the
    targets with the code steps of kb/build.py of tree."""
    folder = Path(folder)
    return [sys.executable, '-B', str(Path(tree) / 'kb' / 'benchmark.py'), 'run', '--targets', *targets,
            '--out', str(folder), '--db', str(folder / 'kb.sqlite3'), '--no-agents']


def move_side_aside(folder, side):
    """Move the folder FOLDER/SIDE of an earlier run of the check aside to FOLDER/moved-aside/SIDE-STAMP (UTC time),
    so that kb/benchmark.py run builds FOLDER/SIDE/kb.sqlite3 anew and measures no database of earlier code. The command
    deletes nothing. Result: the new path, or None without earlier folder."""
    source = Path(folder) / side
    if not source.exists():
        return None
    target = Path(folder) / 'moved-aside' / f'{side}-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")}'
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    return target


def run_benchmark(tree, targets, folder):
    """Run benchmark_command in the folder tree and write its output into folder/benchmark.txt. Result: command,
    returncode, output."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    command = benchmark_command(tree, targets, folder)
    done = run_child(command, tree, output=folder / 'benchmark.txt', kind='benchmark')
    return dict(command=command, returncode=done.returncode, output=str(folder / 'benchmark.txt'))


def compare_runs(before, after, tolerance=0, scorer=None):
    """Run kb/benchmark.py compare --tolerance TOLERANCE before after (the file scorer, else BENCHMARK). Result: the JSON result of the
    command. ValueError for an exit code other than 0 (check passed), 1 (check failed) and COMPARE_NO_RESULT (check
    without result: passed null) or for an output without JSON."""
    done = run_child([sys.executable, '-B', str(scorer or BENCHMARK), 'compare', '--tolerance', str(tolerance), str(before),
                      str(after)], kind='benchmark')
    if done.returncode not in (0, 1, COMPARE_NO_RESULT):
        raise ValueError(f'kb/benchmark.py compare: exit code {done.returncode}: {done.stderr.strip()}')
    try:
        return json.loads(done.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(f'kb/benchmark.py compare: no JSON output ({error})') from None


def test_record(tests):
    """The keys of a test measure that benchmark.compare_tests reads, or None without a measure."""
    return {key: tests[key] for key in (*REPORTED_COUNTS, 'failed', 'outcomes') if key in tests} \
        if isinstance(tests, dict) else None


def write_test_counts(measures_file, folder):
    """Write the test counts, failed and outcomes of the measures file measures_file into folder/tests.json. No
    file when the measures file or its test counts are absent. Result: the path or None."""
    measures = read_json_file(measures_file)
    tests = (measures or {}).get('tests')
    path = Path(folder) / 'tests.json'
    path.unlink(missing_ok=True)
    if not isinstance(tests, dict):
        return None
    write_json(path, test_record(tests))
    return path


def revert_message(iteration, change):
    """The commit message of the revert of an applied change in an earlier version, only to find its commits:
    revert(SCOPE): iteration N, the generalization check failed, CHANGE (message_parts)."""
    scope, title = message_parts(change['files'], change.get('reason'))
    return f'revert({scope}): iteration {iteration}, {GENERALIZATION_REASON}, {title}'


def commit_with_subject(root, subject, tag):
    """The newest commit of the range TAG..HEAD (HEAD without tag) of root whose subject equals subject, else None."""
    log = git(root, 'log', '--format=%H %s', f'{tag}..HEAD' if tag else 'HEAD')
    if log.returncode != 0:
        raise ValueError(f'git log: {log.stderr.strip()}')
    for line in log.stdout.splitlines():
        commit, _, text = line.partition(' ')
        if text == subject:
            return commit
    return None


def revert_change(context, change, folder):
    """Revert the commit of the applied change change of step builder-change and write its proposal (write_proposal).
    The command writes the reverse diff of the commit into folder/revert-K.patch and applies and commits it
    (apply_to_repo: explicit path list, commit lock). A resume takes the commit of the range TAG..HEAD (tag of step
    start) whose subject equals the message of the revert (commit_with_subject) and applies no second reverse diff.
    Result: the change with the status proposal, the keys proposal, revert_commit and the reason in kept_as_proposal."""
    root, iteration, number = context['root'], context['iteration'], change['number']
    files = change['files']
    message = public_change_message(reverting=True, files=files)
    diff = git(root, 'diff', '--binary', change['commit'], f'{change["commit"]}^', '--', *files)
    if diff.returncode != 0 or not diff.stdout:
        raise ValueError('read the reverse diff of the approved change')
    patch = Path(folder) / f'revert-{number}.patch'
    patch.parent.mkdir(parents=True, exist_ok=True)
    patch.write_text(diff.stdout, encoding='utf-8')
    tag = (context['outputs'].get('start') or {}).get('tag')
    revert = (commit_of_patch(root, patch, files, message, tag)
              or commit_of_patch(root, patch, files, legacy_public_change_message(reverting=True, files=files), tag)
              or commit_of_patch(root, patch, files, legacy_public_change_message(reverting=True), tag))
    if not revert:
        revert = commit_of_patch(root, patch, files, revert_message(iteration, change), tag)
    if not revert:
        revert = apply_to_repo(root, patch, files, message)
    record = read_stored(change['change'])
    patch_file = loop_custody.sibling_patch(root, paths.local(change['change']), record['patch'])
    finding = change.get('finding') or {}
    proposal = write_proposal(Path(context['out']) / f'iteration-{iteration}' / 'proposals', number, iteration, record,
                              files, patch_file.read_text(encoding='utf-8'), change.get('test_result'), root,
                              context.get('target_name') or (target_name_of(context['entry'])
                                                             if context.get('entry') else None),
                              finding_keys_of(context, finding.get('check'), finding.get('item')))
    change.update(status='proposal', proposal=str(proposal), revert_commit=revert, revert_message=message,
                  kept_as_proposal=list(change.get('kept_as_proposal') or []) + [GENERALIZATION_REASON])
    return change


def revert_applied_changes(context, folder):
    """Turn each applied change of DIR/iteration-N/builder-change/builder-change.json into a proposal (revert_change):
    the command updates builder-change.json, changes/K.result.json, the task builder-change.K (result proposal) and
    adds the task builder-change.K.revert (kind commit, level 1) to tasks.jsonl. The command reverts the applied changes
    from the newest commit to the oldest commit: the reverse diff of an older commit then applies on HEAD also when a
    newer change of the iteration changed the same lines. A failure of one revert writes into
    to-review.md and stops no other revert. Result: one record per applied change (number, commit, revert_commit,
    proposal, error)."""
    path = (context['outputs'].get('builder-change') or {}).get('builder_change')
    summary = read_json_file(path)
    if not summary:
        return []
    records, tasks, reverted = [], [], {}
    applied = [change for change in summary.get('changes', []) if change.get('status') == 'applied'
               and change.get('commit')]
    for change in reversed(applied):
        record = dict(number=change['number'], commit=change['commit'], revert_commit=None, proposal=None, error=None)
        try:
            revert_change(context, change, folder)
            record.update(revert_commit=change['revert_commit'], proposal=change['proposal'])
            write_json(paths.local(path).parent / 'changes' / f'{change["number"]}.result.json', change)
            reverted[f'builder-change.{change["number"]}'] = change
            tasks.append(dict(task_id=f'builder-change.{change["number"]}.revert', kind='commit', difficulty_level=1,
                              task_size=1, actual_size={'files': len(change['files'])},
                              agent=context['run_config']['difficulty_levels'].get('1'), origin='code', result='done',
                              seconds=None, commit=change['revert_commit']))
        except Exception as error:  # a failure of one revert stops no other revert
            record['error'] = f'{type(error).__name__}: {error}'
            append_review(review_file(context), f'Step measure-after: revert of change {change["number"]}',
                          f'Iteration {context["iteration"]}: the generalization check failed; the revert of commit '
                          f'`{change["commit"]}` failed: {record["error"]}. The change stays applied. File: `{path}`.')
        records.append(record)
    write_json(path, summary)
    lines = read_jsonl(tasks_path(context))
    for task in lines:
        if task['task_id'] in reverted:
            task['result'] = 'proposal'
    write_jsonl(tasks_path(context), lines)
    if tasks:
        record_tasks(tasks_path(context), tasks)
    return records


def generalization_check(context, outputs):
    """The generalization check of the key generalization (targets, out) of the iteration file. The command copies the
    tracked files of the tag of step start and of HEAD (copy_tracked) into OUT/trees/before and OUT/trees/after, moves
    an earlier folder OUT/SIDE aside (move_side_aside), and runs kb/benchmark.py run of each copy on the targets with
    --out OUT/before or OUT/after and --db OUT/SIDE/kb.sqlite3 (run_benchmark: the run builds the database from the
    targets). Then one measure code scores both databases into OUT/SIDE/score (score_side): kb/benchmark.py of the tag
    (key scorer; the running code when the tag holds no such file). The keys scorer_changed and scorer_files name a
    change of this code between the two commits. The command writes the test record of step measure into
    OUT/before/score/tests.json and of step measure-after into OUT/after/score/tests.json, runs kb/benchmark.py compare
    on both score folders (compare_runs) and removes the copies. A failed check turns each applied change of the iteration into a proposal
    (revert_applied_changes). A run or a compare that fails, or a compare without result (passed null: a measure of M1
    to M5 without value in one run folder, or no measure of M1 to M5 with a value in both), gives the status
    unavailable. The key not_measured lists the measures with the move not measured (no entry in both run folders): a
    status passed covers no such measure. A status unavailable means: the command reverts nothing and writes the cause
    into to-review.md. Before the reverts, the command writes OUT/generalization.json with the compare result, the status
    failed and the commit head (HEAD of the side after). A resume that reads this file with the status failed, the same
    iteration and the same tag runs no benchmark again and goes on with the reverts; the records of the earlier reverts
    stay in the key reverted. Result: the content of OUT/generalization.json (status passed, failed or unavailable)."""
    root, entry, iteration = context['root'], context['entry'], context['iteration']
    folder = Path(context['out']) / entry['generalization']['out']
    targets = [str(repo_path(root, path).resolve()) for path in entry['generalization']['targets']]
    tag = (context['outputs'].get('start') or {}).get('tag')
    earlier = read_json_file(folder / GENERALIZATION_FILE)
    if (isinstance(earlier, dict) and earlier.get('status') == 'failed' and earlier.get('iteration') == iteration
            and earlier.get('tag') == tag):
        return revert_failed_check(context, folder, earlier)
    check = dict(iteration=iteration, targets=targets, out=str(folder), tag=tag, head=None, runs={}, test_counts={},
                 scorer=None, scorer_changed=None, scorer_files=[], compare=None, status=None, worse=[], unavailable=[],
                 not_measured=[], reverted=[], errors=[],
                 file=str(folder / GENERALIZATION_FILE))
    head = git(root, 'rev-parse', 'HEAD')
    if head.returncode == 0:
        check['head'] = head.stdout.strip()
    else:
        check['errors'].append(f'after: git rev-parse HEAD: {head.stderr.strip()}')
    for side, revision in (('before', tag), ('after', check['head'])):
        if revision is None:
            if side == 'before':
                check['errors'].append(f'{side}: step start holds no tag')
            continue
        tree = folder / 'trees' / side
        try:
            if tree.exists():
                shutil.rmtree(tree)
            moved = move_side_aside(folder, side)
            if moved:
                check.setdefault('moved_aside', {})[side] = str(moved)
            copy_tracked(root, tree, revision)
            run_result = run_benchmark(tree, targets, folder / side)
            check['runs'][side] = run_result
            if run_result['returncode'] != 0:
                check['errors'].append(f'{side}: kb/benchmark.py run exit code {run_result["returncode"]} (output '
                                       f'{run_result["output"]})')
        except Exception as error:
            check['errors'].append(f'{side}: {type(error).__name__}: {error}')
    tree = folder / 'trees' / 'before'
    scorer = tree / 'kb' / 'benchmark.py'
    scorer = scorer if scorer.is_file() else None
    try:
        if not check['errors']:
            check['scorer'] = f'kb/benchmark.py of {tag}' if scorer else 'kb/benchmark.py of the running code'
            check['scorer_files'] = scorer_change(root, tree, tag, check['head'])
            check['scorer_changed'] = bool(check['scorer_files'])
            if check['scorer_changed']:
                append_review(review_file(context), 'Step measure-after: the change touches the measure code',
                              f'Iteration {iteration}: {scorer_text(check["scorer_files"])}. File: `{check["file"]}`.')
        for side in ('before', 'after') if not check['errors'] else ():
            scored = score_side(root, folder, side, targets, scorer)
            check['runs'][side]['score'] = scored
            if scored['returncode'] != 0:
                check['errors'].append(f'{side}: the measure code gave the exit code {scored["returncode"]} (output '
                                       f'{scored["output"]})')
        compare_generalization(context, check, folder, outputs, scorer)
    except Exception as error:
        check['errors'].append(f'score: {type(error).__name__}: {error}')
    finally:
        shutil.rmtree(folder / 'trees', ignore_errors=True)
    if not check['errors']:
        check['worse'] = check['compare'].get('worse', [])
        check['unavailable'] = check['compare'].get('unavailable', [])
        check['not_measured'] = [entry['code'] for entry in check['compare'].get('measures', [])
                                 if entry.get('move') in (NOT_MEASURED, ABSENT)]
        if check['compare'].get('passed') is None and not check['worse']:
            check['errors'].append(f'compare: no result; {result_cause(check["compare"])}')
    if check['errors']:
        check['status'] = UNAVAILABLE
        append_review(review_file(context), 'Step measure-after: generalization check unavailable',
                      f'Iteration {iteration}: {"; ".join(check["errors"])}. The command reverts no change. File: '
                      f'`{check["file"]}`.')
    else:
        check['status'] = 'passed' if check['compare']['passed'] else 'failed'
    write_json(folder / GENERALIZATION_FILE, check)
    if check['status'] == 'failed':
        append_review(review_file(context), 'Step measure-after: generalization check failed',
                      f'Iteration {iteration}: the measures {", ".join(check["worse"])} moved in their bad direction. '
                      f'The command turns each applied change into a proposal. File: `{check["file"]}`.')
        return revert_failed_check(context, folder, check)
    return check


def compare_generalization(context, check, folder, outputs, scorer):
    """Write the test records of both sides beside their scores and compare the two scores (compare_runs)."""
    for side, measures_file in (('before', (context['outputs'].get('measure') or {}).get('measures')),
                                ('after', outputs.get('measures'))):
        written = write_test_counts(measures_file, folder / side / 'score')
        check['test_counts'][side] = str(written) if written else None
    if not check['errors']:
        try:
            check['compare'] = compare_runs(folder / 'before' / 'score', folder / 'after' / 'score', scorer=scorer)
        except Exception as error:
            check['errors'].append(f'compare: {type(error).__name__}: {error}')


def revert_failed_check(context, folder, check):
    """The reverts of the failed check check (revert_applied_changes). The records of the reverts join the records of
    an earlier call (key reverted, one record per change number). Result: check, written into OUT/generalization.json."""
    records = {record['number']: record for record in check.get('reverted') or []}
    for record in revert_applied_changes(context, folder):
        records[record['number']] = record
    check['reverted'] = list(records.values())
    write_json(folder / GENERALIZATION_FILE, check)
    return check


def measured_by(check, measured):
    """True when a measure of the list measured (collect_defects) reports the findings of the check name check."""
    for name in measured:
        prefix = MEASURE_PREFIX.get(name, name)
        if check == prefix or check.startswith(prefix + '.'):
            return True
    return False


def closure_records(index, item, start=None):
    """The closure check of an item (kb/IMPROVEMENT-LOOP.md, section "Gaps, unknowns and faults") on the database of
    the RecordIndex index. Result: one dict(record, cited, extracted, changed) per record of the item. The records of
    the item: each row of kb_meaning whose meaning_id or entity_id is a text of the item (record kb_meaning:ID); each
    lexical form, occurrence, passage, section, edition or document that a text of the item names (record TEXT,
    passages of RecordIndex.text_record); each asserted row of kb_fact whose subject is a text of the item (record
    kb_fact:ID). cited: the passages that the record cites. extracted: the passages of cited whose edition has a row of
    src_extraction_record. changed: true when the iteration added or changed the record: a row of the record, or the
    rows of src_extraction_record of the edition of a cited passage, have a content digest (RecordIndex.digests) other
    than the digest of start (the digests of records-start.json, dict 'TABLE:KEY' to digest); a row without digest in
    start is a row that the iteration added. The digest of src_extraction_record takes only the column text_sha256
    (DIGEST_COLUMNS): a new run of the step verify-extraction of kb/build.py changes no record. start None: changed false. An empty list: the item names no record of the
    database."""
    records = {}
    for text in cells(item):
        meanings = index.rows(('kb_meaning',), 'SELECT meaning_id,passage_id FROM kb_meaning WHERE meaning_id=? OR '
                                               'entity_id=?', (text, text))
        for meaning, passage in meanings:
            records.setdefault(f'kb_meaning:{meaning}', set()).update({passage} - {None})
        if not meanings:
            passages_ = index.text_record(text)
            if passages_ is not None:
                records.setdefault(text, set()).update(passages_)
        for fact, passage in index.rows(('kb_fact',), "SELECT fact_id,passage_id FROM kb_fact WHERE subject=? AND "
                                                      "origin='asserted'", (text,)):
            records.setdefault(f'kb_fact:{fact}', set()).update({passage} - {None})
    result = []
    for record, cited in sorted(records.items()):
        extracted = set()
        for passage in cited:
            extracted |= index.values(
                ('src_source_passage', 'document_section', 'src_extraction_record'),
                'SELECT p.passage_id FROM src_source_passage p JOIN document_section s USING(section_id) WHERE '
                'p.passage_id=? AND EXISTS(SELECT 1 FROM src_extraction_record x WHERE x.edition_id=s.edition_id)',
                (passage,))
        changed = False
        if start is not None:
            current = {}
            kind, _, key = record.partition(':')
            if kind in ('kb_meaning', 'kb_fact') and key:
                current.update(index.digests(kind, dict(RECORD_TABLES)[kind], key))
            else:
                for table, column in TEXT_RECORD_TABLES:
                    current.update(index.digests(table, column, record))
            for passage in cited:
                for edition in index.values(('src_source_passage', 'document_section'),
                                            'SELECT s.edition_id FROM src_source_passage p JOIN document_section s '
                                            'USING(section_id) WHERE p.passage_id=?', (passage,)):
                    current.update(index.digests('src_extraction_record', 'edition_id', edition))
            changed = any(start.get(name) != digest for name, digest in current.items())
        result.append(dict(record=record, cited=sorted(cited), extracted=sorted(extracted), changed=changed))
    return result


def finding_brief(line):
    return dict({key: line[key] for key in ('check', 'item', 'cause', 'affected', 'status')},
                **({'reopen_count': line['reopen_count']} if line.get('reopen_count') else {}))


def against_of(context):
    """The changes of the iteration that a finding of another target, reopened by step close, counts against:
    content_change (true when step content-change ran kb/build.py: key command of content-change.json) and commits
    (the commits of the changes of builder-change.json with the status applied: a change that step measure-after
    reverted has the status proposal and counts not)."""
    outputs = context['outputs']
    content = read_json_file((outputs.get('content-change') or {}).get('content_change'))
    builder = read_json_file((outputs.get('builder-change') or {}).get('builder_change'))
    changes = builder.get('changes', []) if isinstance(builder, dict) else []
    return dict(content_change=bool(isinstance(content, dict) and content.get('command')),
                commits=[change['commit'] for change in changes
                         if change.get('status') == 'applied' and change.get('commit')])


def step_close(context):
    """Step close (module text): the status of each finding of the knowledge base of DIR/findings.jsonl from the
    measures of step measure-after, the closure check of each finding with the cause content, and the findings that
    the measures after the change report for the first time, into DIR/findings.jsonl and
    DIR/iteration-N/close/close.json."""
    root, folder, entry, iteration = context['root'], context['folder'], context['entry'], context['iteration']
    measures = read_stored(context['outputs']['measure-after']['measures'])
    found, measured = collect_defects(folder, measures)
    name = context.get('target_name') or target_name_of(entry)
    path = Path(context['out']) / 'findings.jsonl'
    lines = read_findings(path)
    result = dict(iteration=iteration, kb=entry['kb'], measured=measured, closed=[], reopened=[], opened=[],
                  without_extracted_passage=[], no_record=[], no_iteration_record=[], unmeasured=[], test_not_passed=[],
                  reopened_other_target=[], against=against_of(context))
    start = read_json_file((context['outputs'].get('start') or {}).get('records'))
    start = start.get('digests') if isinstance(start, dict) else None
    index = RecordIndex(repo_path(root, entry['db']))
    try:
        domains = {number: index.domain_tree(target['domain_id']) for number, target in enumerate(entry['target'])
                   if target['kind'] == 'domain'}
        known = set()
        for line in lines:
            if line['kb'] != entry['kb']:
                continue
            key = pair_key(line['check'], line['item'])
            known.add(key)
            defect = found.get(key)
            if defect is not None:
                line.update(affected=len(defect['rows']), last_iteration=iteration)
                if line['status'] == 'closed':
                    reopen(line, iteration, 'close', name)
                    record = dict(check=defect['check'], item=defect['item'], cause=defect['cause'],
                                  refs={part: sorted(value) for part, value in index.row_refs(defect['rows']).items()})
                    brief = dict(finding_brief(line), in_target=bool(in_target(record, entry['target'], domains)),
                                 targets=line['targets'], closed_by=line['closed_by'])
                    result['reopened'].append(brief)
                    if not brief['in_target']:
                        result['reopened_other_target'].append(brief)
                continue
            if line['status'] not in OPEN_STATUSES:
                continue
            if not measured_by(line['check'], measured):
                result['unmeasured'].append(finding_brief(line))
                continue
            items = test_items([line])
            outcome = benchmark.test_outcome(measures['tests'].get('outcomes'), items[0]) if items else 'passed'
            if outcome != 'passed':
                result['test_not_passed'].append(dict(finding_brief(line),
                                                      outcome=outcome or 'identifiers not recorded'))
                continue
            extracted = []
            if line['cause'] == 'content':
                records = closure_records(index, line['item'], start)
                if not records:
                    result['no_record'].append(finding_brief(line))
                    continue
                records = [{key: record[key] for key in ('record', 'cited', 'extracted')} for record in records
                           if record['changed']]
                if not records:
                    result['no_iteration_record'].append(dict(
                        finding_brief(line), cause='no record of the item that the iteration added or changed' if
                        start is not None else 'no content digests of the records at the start of the iteration'))
                    continue
                without = [record for record in records if not record['extracted']]
                if without:
                    cited = sorted({passage for record in records for passage in record['cited']})
                    result['without_extracted_passage'].append(dict(finding_brief(line), cited=cited, records=without))
                    continue
                extracted = sorted({passage for record in records for passage in record['extracted']})
            line.update(status='closed', closed_by=iteration)
            result['closed'].append(dict(finding_brief(line), passages=extracted))
        for key, defect in sorted(found.items()):
            if key in known:
                continue
            record = dict(check=defect['check'], item=defect['item'], cause=defect['cause'],
                          affected=len(defect['rows']),
                          refs={name: sorted(value) for name, value in index.row_refs(defect['rows']).items()})
            if not in_target(record, entry['target'], domains):
                continue
            line = dict(check=defect['check'], item=defect['item'], kb=entry['kb'], cause=defect['cause'],
                        affected=len(defect['rows']), first_iteration=iteration, last_iteration=iteration,
                        status='not fixed', closed_by=None, targets=[name], reopened_by=None, reopen_count=0)
            lines.append(line)
            result['opened'].append(finding_brief(line))
    finally:
        index.close()
    if start is None and result['no_iteration_record']:
        append_review(review_file(context), 'Step close: no content digests of the records at the start',
                      f'Iteration {iteration}: the output of step start names no file {RECORDS_START_FILE}. The '
                      f'closure check keeps {len(result["no_iteration_record"])} findings with the cause content not fixed '
                      f'(key no_iteration_record of `{folder / CLOSE_FILE}`).')
    write_jsonl(path, lines)
    write_json(folder / CLOSE_FILE, result)
    return dict(close=str(folder / CLOSE_FILE), file=str(path),
                **{key: len(result[key]) for key in ('closed', 'reopened', 'opened', 'without_extracted_passage',
                                                     'no_record', 'no_iteration_record', 'unmeasured',
                                                     'test_not_passed',
                                                     'reopened_other_target')})


def commit_database(root, db, iteration):
    """Commit the database file db (explicit path, commit lock). Result: dict(status, commit, message, cause); status
    committed, no change (the file holds no uncommitted change), not committed (a database outside the repository, a
    path that Git ignores or does not track, Git not available) or failed (a failed git command)."""
    root = Path(root).resolve()
    try:
        relative = str(Path(db).resolve().relative_to(root))
    except ValueError:
        return dict(status='not committed', commit=None, cause=f'the database {db} lies outside the repository {root}')
    errors = path_errors([relative])
    if errors:
        return dict(status='not committed', commit=None, cause='; '.join(errors))
    try:
        status = git(root, 'status', '--porcelain', '--', relative)
        if status.returncode != 0:
            return dict(status='not committed', commit=None, cause=f'git status: {status.stderr.strip()}')
        if not status.stdout.strip():
            if git(root, 'check-ignore', '-q', '--', relative).returncode == 0:
                return dict(status='not committed', commit=None, cause=f'Git ignores the database {relative}')
            return dict(status='no change', commit=None, cause=f'the database {relative} holds no uncommitted change')
        if not git(root, 'ls-files', '--', relative).stdout.strip():
            # Only the user decides which databases enter the repository.
            return dict(status='not committed', commit=None, cause=f'Git does not track the database {relative}')
        message = f'chore({Path(relative).parts[0]}): iteration {iteration}, database of the knowledge base'
        try:
            return dict(status='committed', commit=commit_change(root, [relative], message), message=message)
        except ValueError as error:
            return dict(status='failed', commit=None, message=message, cause=str(error))
    except OSError as error:
        return dict(status='not committed', commit=None, cause=f'Git is not available ({error})')


def measure_summary(outputs):
    """The summary of the measures.json of the outputs of step measure or measure-after, or unavailable."""
    path = (outputs or {}).get('measures')
    measures = read_json_file(path)
    if measures is None:
        return UNAVAILABLE
    gate = measures.get('gate')
    checks = UNAVAILABLE
    if isinstance(gate, dict):
        checks = {}
        for check, value in gate['checks'].items():
            defects = value.get('defects')
            checks[check] = dict(status=value.get('status'), defects=defects if defects == UNAVAILABLE else sum(
                defects.values()), **{key: value[key] for key in GATE_INFORMATION if value.get(key)})
    tests = measures.get('tests')
    open_work = measures.get('build_open_work')
    return dict(file=str(path), gate=checks, competency_queries=measures.get('competency_queries', UNAVAILABLE),
                held_out=measures.get('held_out'),
                tests=tests if not isinstance(tests, dict) else {key: tests[key] for key in REPORTED_COUNTS
                                                                 if key in tests},
                build_open_work=open_work.get('count') if isinstance(open_work, dict) else open_work,
                errors=measures.get('errors', {}), not_stored=measures.get('not_stored', {}))


def lines_without_passage(close):
    """The list without_extracted_passage of close.json. A file of an earlier version names it open_without_passage."""
    close = close or {}
    return close.get('without_extracted_passage', close.get('open_without_passage', []))


def failed_checks(summary, step, close):
    """The failed checks of the measure summary summary of the step step and the items of the closure check of
    close.json."""
    failed = []
    if isinstance(summary, dict):
        if isinstance(summary['gate'], dict):
            failed += [dict(value, step=step, check=check) for check, value in summary['gate'].items()
                       if value['status'] in ('FAIL', 'ERROR', 'UNDETERMINED') or value.get('information')]
        if isinstance(summary['competency_queries'], dict):
            keys = ('status', 'not_passed', 'no_level', 'without_block', *GATE_INFORMATION)
            failed += [dict(step=step, check=check, **{key: value[key] for key in keys if value.get(key) is not None})
                       for check, value in summary['competency_queries'].items() if isinstance(value, dict)
                       and (value.get('status') != 'PASS' or value.get('information') or value.get('no_level')
                            or value.get('without_block'))]
        held_out = summary.get('held_out')
        if isinstance(held_out, dict) and held_out.get('not_passed'):
            failed.append(dict(step=step, check='held_out', not_passed=held_out['not_passed']))
        tests = summary['tests']
        if isinstance(tests, dict) and any(tests.get(key) for key in FAILURE_COUNTS):
            failed.append(dict(step=step, check='tests', **{key: tests[key] for key in FAILURE_COUNTS if key in tests}))
    for item in lines_without_passage(close):
        failed.append(dict(step='close', check='closure.cited_extracted_passage', finding=item['check'],
                           item=item['item'], cited=item['cited'], records=item.get('records', [])))
    for item in (close or {}).get('no_record', []):
        failed.append(dict(step='close', check='closure.record_of_item', finding=item['check'], item=item['item']))
    for item in (close or {}).get('test_not_passed', []):
        failed.append(dict(step='close', check='tests.outcome', finding=item['check'], item=item['item'],
                           outcome=item['outcome'],
                           cause=f'the finding stays not fixed: its test has the outcome {item["outcome"]}, not passed'))
    for item in (close or {}).get('no_iteration_record', []):
        failed.append(dict(step='close', check='closure.record_of_iteration', finding=item['check'],
                           item=item['item'], cause=item['cause']))
    return failed


def read_json_file(path):
    """The JSON value of the file path, or None when the path is empty or the file is absent."""
    return read_stored(path) if path and paths.local(path).is_file() else None


def seconds_between(start, end):
    try:
        return int((datetime.strptime(end, '%Y-%m-%dT%H:%M:%SZ') - datetime.strptime(
            start, '%Y-%m-%dT%H:%M:%SZ')).total_seconds())
    except (TypeError, ValueError):
        return None


def not_fixed_counts(lines, reopened, iteration):
    """The count of the findings that are not fixed, before and after the iteration. reopened: the findings that the
    iteration reopened. A finding that the iteration opened did not stand in the findings file before."""
    back = {(item['check'], item['item']) for item in reopened}
    before = [line for line in lines if line.get('first_iteration') != iteration
              and (line['status'] in OPEN_STATUSES and (line['check'], line['item']) not in back
                   or line['status'] == 'closed' and line.get('closed_by') == iteration)]
    return dict(before=len(before), after=sum(line['status'] in OPEN_STATUSES for line in lines))


def report_value(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def report_text(report):
    """The text of report.md: one section per entry of REPORT_SECTIONS, in this order, with one line per key."""
    lines = [f'# Report of iteration {report["identity"]["iteration"]} of {report["identity"]["kb"]}', '']
    for number, (key, title) in enumerate(REPORT_SECTIONS, 1):
        lines += [f'## {number}. {title}', '']
        lines += [f'- `{name}`: {report_value(value)}' for name, value in report[key].items()]
        lines.append('')
    return '\n'.join(lines)


def step_report(context):
    """Step report (module text): the commit of the database file, the end of the line of DIR/iterations.jsonl,
    DIR/iteration-N/report.json and DIR/iteration-N/report.md with the sections of REPORT_SECTIONS."""
    root, entry, iteration = context['root'], context['entry'], context['iteration']
    out, outputs = Path(context['out']), context['outputs']
    folder = out / f'iteration-{iteration}'
    database = commit_database(root, repo_path(root, entry['db']), iteration)
    if database['status'] == 'failed':
        append_review(review_file(context), 'Step report: commit of the database',
                      f'Iteration {iteration}: {database["cause"]}. File: `{entry["db"]}`.')
    head = git(root, 'rev-parse', '--verify', '-q', 'HEAD^{commit}')
    end = now()
    path = out / 'iterations.jsonl'
    lines = read_jsonl(path)
    line = next((record for record in lines if record.get('iteration') == iteration), None)
    if line is not None:
        line['end'] = end
        write_jsonl(path, lines)
    close = read_json_file((outputs.get('close') or {}).get('close'))
    findings = read_json_file((outputs.get('findings') or {}).get('findings'))
    builder = read_json_file((outputs.get('builder-change') or {}).get('builder_change'))
    content = read_json_file((outputs.get('content-change') or {}).get('content_change'))
    selection = read_json_file((outputs.get('select') or {}).get('selection'))
    before, after = measure_summary(outputs.get('measure')), measure_summary(outputs.get('measure-after'))
    all_lines = [record for record in read_jsonl(out / 'findings.jsonl') if record['kb'] == entry['kb']]
    reopened = [finding_brief(record) for record in (findings or {}).get('records', [])
                if record.get('status') == 'reopened']
    proposals = sorted(str(file) for file in (out / f'iteration-{iteration}' / 'proposals').glob('P-*.json')
                       if not file.name.endswith('.apply.json'))
    state = read_json_file(out / 'state.json') or {}
    steps = [dict(step=record['step'], status=record['status'], reason=record.get('reason'))
             for record in state.get('finished', []) if record.get('iteration') == iteration
             and record['status'] != 'done']
    refusals = (read_json_file(out / 'refusals.json') or {}).get('refusals', [])
    unavailable = [dict(step=name, measure=key, error=summary['errors'].get(MEASURE_ERROR_KEY.get(key, key)))
                   for name, summary in
                   (('measure', before), ('measure-after', after)) if isinstance(summary, dict)
                   for key in ('gate', 'competency_queries', 'held_out', 'tests', 'build_open_work')
                   if summary.get(key) == UNAVAILABLE]
    unavailable += [dict(step=name, measure='measures.json', error='no file') for name, summary in
                    (('measure', before), ('measure-after', after)) if summary == UNAVAILABLE]
    generalization = read_json_file((outputs.get('measure-after') or {}).get('generalization'))
    if (generalization or {}).get('status') == UNAVAILABLE:
        unavailable.append(dict(step='measure-after', measure='generalization',
                                error='; '.join(generalization.get('errors') or [])))
    tasks = finish_tasks(out / f'iteration-{iteration}' / TASKS_FILE)
    round_info = context.get('round') or {}
    report = dict(
        identity=dict(kb=entry['kb'], iteration=iteration,
                      target_name=context.get('target_name') or target_name_of(entry),
                      round=round_info.get('round'), seed=round_info.get('seed'),
                      position=round_info.get('position'), positions=round_info.get('positions'),
                      iteration_tests=(context.get('run_config') or {}).get('iteration_tests', 'suite'),
                      tag=(line or {}).get('tag'),
                      commit_at_start=(line or {}).get('commit'),
                      commit_at_end=head.stdout.strip() if head.returncode == 0 else None,
                      database=entry['db'], database_commit=database),
        input_and_target=dict(input=entry['input'], target=entry['target'],
                              selected=[{key: record[key] for key in ('check', 'item', 'cause', 'affected')}
                                        for record in (selection or {}).get('selected', [])]),
        measures=dict(before=before, after=after),
        findings=dict(not_fixed=not_fixed_counts(all_lines, reopened + (close or {}).get('reopened', []), iteration),
                      opened=[finding_brief(record) for record in all_lines
                              if record.get('first_iteration') == iteration],
                      closed=[finding_brief(record) for record in all_lines
                              if record.get('closed_by') == iteration and record['status'] == 'closed'],
                      reopened=reopened + (close or {}).get('reopened', []),
                      without_extracted_passage=lines_without_passage(close),
                      no_record=(close or {}).get('no_record', []),
                      no_iteration_record=(close or {}).get('no_iteration_record', []),
                      unmeasured=(close or {}).get('unmeasured', []),
                      test_not_passed=(close or {}).get('test_not_passed', []),
                      imported_not_fixed=sum(1 for record in all_lines if record.get('cause') == IMPORTED_CAUSE
                                             and record['status'] in OPEN_STATUSES),
                      reopened_other_target=dict(
                          findings=(findings or {}).get('reopened_other_target', []),
                          close=[dict(item, against=(close or {}).get('against'))
                                 for item in (close or {}).get('reopened_other_target', [])])),
        changes_and_proposals=dict(
            builder_changes=[{key: change.get(key) for key in ('number', 'finding', 'status', 'commit', 'proposal',
                                                               'kept_as_proposal', 'cause')}
                             for change in (builder or {}).get('changes', [])],
            proposals=proposals,
            reopened_against=len((close or {}).get('reopened_other_target', [])),
            content_change={key: (content or {}).get(key) for key in ('build_step', 'agent_steps', 'items',
                                                                      'returncode', 'build_status', 'next_step')},
            generalization=None if generalization is None else {
                key: generalization.get(key) for key in ('file', 'status', 'worse', 'unavailable', 'reverted',
                                                         'errors')}),
        failed_checks=dict(checks=failed_checks(after if after != UNAVAILABLE else before,
                                                'measure-after' if after != UNAVAILABLE else 'measure', close)
                           + ([dict(step='measure-after', check='generalization', worse=generalization['worse'])]
                              if (generalization or {}).get('status') == 'failed' else [])),
        missing_inputs=dict(refusals=refusals, unavailable_measures=unavailable, steps=steps),
        tasks=dict(tasks=[{key: task.get(key) for key in ('task_id', 'kind', 'difficulty_level', 'task_size',
                                                          'actual_size', 'result', 'seconds')} for task in tasks],
                   by_program=sum(task.get('difficulty_level') == 1 and task.get('origin') == 'code'
                                  and task.get('result') == 'done' for task in tasks),
                   file=str(out / f'iteration-{iteration}' / 'tasks.jsonl')),
        cost=dict(agent_calls=sum(task.get('rounds') or 1 for task in tasks
                                  if task.get('agent') and task.get('origin') != 'code'),
                  task_seconds=sum(task['seconds'] for task in tasks if isinstance(task.get('seconds'), (int, float))),
                  iteration_seconds=seconds_between((line or {}).get('start'), end),
                  cleanup=dict(file=str(folder / 'report' / CLEANUP_FILE)),
                  measures={name: {key: (outputs.get(name) or {}).get(key) for key in ('seconds', 'reused')}
                            for name in ('measure', 'measure-after')}))
    report['sections'] = [key for key, _ in REPORT_SECTIONS]
    # Import at the call: loop_cleanup imports this module.
    import loop_statistics
    report['statistics'] = loop_statistics.derived(report)
    report['statistics']['iteration'].update(start=(line or {}).get('start'), end=end)
    write_json(folder / REPORT_FILE, report)
    (folder / REPORT_TEXT).write_text(report_text(report), encoding='utf-8')
    try:
        import loop_cleanup  # it needs the program of the project log: without it the cleanup stops, and the report stays
        cleanup = loop_cleanup.end_iteration(root, out, iteration, context)
    except Exception as error:  # the report exists, and the raw files stay
        cleanup = dict(status='stopped', stopped_at=None, reason=f'{type(error).__name__}: {error}', errors=[], bytes=0)
    for error in ([f'The cleanup stopped at {cleanup["stopped_at"] or "its start"}: {cleanup["reason"]}. The raw files '
                   'stay. kb/loop_cleanup.py run repeats it.'] if cleanup['status'] == 'stopped' else cleanup['errors']):
        append_review(review_file(context), 'Step report: cleanup of temporary files', error)
    return dict(report=str(folder / REPORT_TEXT), report_json=str(folder / REPORT_FILE),
                database_commit=database['status'], commit=report['identity']['commit_at_end'],
                cleanup=str(folder / 'report' / CLEANUP_FILE), cleanup_bytes=cleanup['bytes'],
                cleanup_status=cleanup['status'], cleanup_reason=cleanup['reason'])


# Cleanup of temporary files (module text, step report; kb/IMPROVEMENT-LOOP.md, section "Cleanup"): the count of
# iterations whose temporary files stay, the files of an older iteration folder that stay, and the patterns of the
# records of replaced build steps (kb/build.py rerun_from).
KEEP_ITERATIONS = 3
KEPT_ITERATION_FILES = (REPORT_FILE, REPORT_TEXT, TASKS_FILE, 'proposals', 'to-review.md')
BEFORE_RERUN = re.compile(r'\.before-rerun-([0-9]+)(\.|$)')
CLEANUP_FILE = 'cleanup.json'


def tree_mtime(path):
    """The newest modification time of path and of each file and folder under it."""
    path = Path(path)
    times = [path.stat().st_mtime]
    if path.is_dir() and not path.is_symlink():
        times += [child.stat().st_mtime for child in path.rglob('*') if not child.is_symlink()]
    return max(times)


def remove_path(path, removed):
    """Delete the file or the folder path and add its path and size to removed."""
    path = Path(path)
    size = sum(child.stat().st_size for child in path.rglob('*') if child.is_file()) if path.is_dir() \
        else path.stat().st_size
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()
    removed.append(dict(path=str(path), bytes=size))


def iteration_files(context):
    """The temporary files that no later step reads (module text, step report): the files of the iteration folders older
    than the last KEEP_ITERATIONS iterations, except KEPT_ITERATION_FILES; the stored measures that the last
    KEEP_ITERATIONS iterations did not use; the records of build steps that kb/build.py --rerun replaced before the last
    KEEP_ITERATIONS reruns; the agent work entries of BUILD_OUT/work/STEP/ older than the last KEEP_ITERATIONS iterations.
    An entry of the build folder that is older than the first iteration of DIR stays (key kept_before_loop). The
    database, the source files and the source lists stay. entry None: only the files of DIR. The function removes
    nothing. Result: the rows (path, reason) and the value of kept_before_loop."""
    root, entry, iteration = context['root'], context['entry'], context['iteration']
    out = Path(context['out'])
    db = repo_path(root, entry['db']).resolve() if entry else None
    rows, kept = [], {}

    def add(path, reason):
        if Path(path).resolve() != db:
            rows.append((Path(path), reason))

    oldest_kept = iteration - KEEP_ITERATIONS + 1
    for folder in sorted(out.glob('iteration-*')):
        number = folder.name.split('-', 1)[1]
        if folder.is_dir() and number.isdigit() and int(number) < oldest_kept:
            for child in sorted(folder.iterdir()):
                if child.name not in KEPT_ITERATION_FILES:
                    add(child, f'iteration {number} is older than the last {KEEP_ITERATIONS} iterations')
    start = out / f'iteration-{oldest_kept}' / 'start'
    cutoff = start.stat().st_mtime if oldest_kept > 1 and start.exists() else None
    # An entry of the build folder before the first iteration of this folder belongs to a build outside the loop.
    first = next((line.get('start') for line in read_jsonl(out / 'iterations.jsonl')), None)
    loop_start = datetime.fromisoformat(first).timestamp() if first else None

    def outside_loop(path):
        return loop_start is None or tree_mtime(path) < loop_start

    def keep(path):
        kept.setdefault(str(path.parent), []).append(path.name)

    store = measure_store(context)
    if cutoff is not None and store.is_dir():
        for path in sorted(store.glob('*.json')):
            if path.stat().st_mtime < cutoff:
                add(path, f'the last {KEEP_ITERATIONS} iterations did not use this stored measure')
    if entry:
        build_out = repo_path(root, entry['build_out'])
        state_file = build_out / build.STATE_FILE
        try:
            reruns = len(json.loads(state_file.read_text(encoding='utf-8')).get('reruns') or [])
        except (OSError, ValueError):
            reruns = 0
        replaced = [build_out / build.AGENT_DONE_DIR, build_out / build.CHECKS_DIR, build_out / build.REVIEW_DIR]
        for folder in replaced:
            for path in sorted(folder.glob('*before-rerun-*')) if folder.is_dir() else []:
                match = BEFORE_RERUN.search(path.name)
                if match and int(match.group(1)) <= reruns - KEEP_ITERATIONS:
                    if outside_loop(path):
                        keep(path)
                    else:
                        add(path, f'the last {KEEP_ITERATIONS} reruns replaced this record of a build step')
        work = build_out / 'work'
        review = (build_out / build.REVIEW_DIR).resolve()
        for step in sorted(work.iterdir()) if work.is_dir() else []:
            if not step.is_dir() or step.resolve() == review:
                continue
            for child in sorted(step.iterdir()):
                if outside_loop(child):
                    keep(child)
                elif cutoff is not None and tree_mtime(child) < cutoff:
                    add(child, f'this work entry is older than the last {KEEP_ITERATIONS} iterations')
    return rows, dict(count=sum(map(len, kept.values())), folders={
        name: sorted(names) for name, names in sorted(kept.items())}, cause=None if not kept else
        'no line of iterations.jsonl gives the start of the loop' if loop_start is None else
        f'older than the start of the first iteration of the loop ({first})')


def cleanup_iteration(context):
    """Delete the files of iteration_files at once. Step report uses kb/loop_cleanup.py, which writes a list first. Result:
    the removed paths with their sizes, written into DIR/iteration-N/report/CLEANUP_FILE."""
    iteration = context['iteration']
    result = dict(iteration=iteration, keep_iterations=KEEP_ITERATIONS, removed=[], bytes=0, errors=[], at=now())
    if os.environ.get('IMPROVEMENT_LOOP_PRESERVE_HISTORY') == '1':
        result['retained'] = 'coordinator preserves earlier records'
    else:
        rows, result['kept_before_loop'] = iteration_files(context)
        for path, _ in rows:
            try:
                remove_path(path, result['removed'])
            except OSError as error:
                result['errors'].append(f'{path}: {error}')
        result['bytes'] = sum(item['bytes'] for item in result['removed'])
    write_json(Path(context['out']) / f'iteration-{iteration}' / 'report' / CLEANUP_FILE, result)
    for error in result['errors']:
        append_review(review_file(context), 'Step report: cleanup of temporary files', error)
    return result


def stored_context(root, out, iteration):
    """The context of iteration_files for an earlier call of the loop: the iteration file that DIR/state.json names. Without
    a readable file, entry is None."""
    context = dict(root=Path(root), out=Path(out), iteration=iteration, entry=None, round=None)
    state = stored_value(Path(out) / 'state.json') or {}
    name = (state.get('options') or {}).get('iteration')
    data = read_json_file(name)
    entries = data.get('iterations') if isinstance(data, dict) else None
    index = iteration - state.get('first_iteration', 1)
    if isinstance(entries, list) and 0 <= index < len(entries) and {'db', 'build_out'} <= entries[index].keys():
        context['entry'] = entries[index]
        if isinstance(data.get('round'), dict) and data['round'].get('dir'):
            context['round'] = dict(rdir=str(repo_path(root, data['round']['dir'])))
    return context


STEP_FUNCTIONS.update({'start': step_start, 'measure': step_measure, 'findings': step_findings,
                       'select': step_select, 'builder-change': step_builder_change,
                       'content-change': step_content_change, 'measure-after': step_measure_after,
                       'close': step_close, 'report': step_report})


def check_round_file(data, root=ROOT):
    """The refusal texts of the round file: a JSON object with the keys seed (integer), launch (integer from 1),
    rounds (1 to MAX_LAUNCH_ROUNDS) and targets (a list of 1 to MAX_ROUND_TARGETS different target names) and the
    optional keys probes (check_probes; the folders start at root) and tolerance (a number from 0 to 1). Another key is
    refused."""
    if not isinstance(data, dict):
        return ['round file: no JSON object']
    errors = [f'round file: key {key} unknown' for key in data
              if key not in (*ROUND_FILE_REQUIRED, *ROUND_FILE_OPTIONAL)]
    errors += [f'round file: key {key} missing' for key in ROUND_FILE_REQUIRED if key not in data]
    if 'seed' in data and (not isinstance(data['seed'], int) or isinstance(data['seed'], bool)):
        errors.append('round file: seed is no integer')
    if 'launch' in data and not positive_int(data['launch']):
        errors.append('round file: launch is no integer from 1')
    if 'rounds' in data and (not positive_int(data['rounds']) or data['rounds'] > MAX_LAUNCH_ROUNDS):
        errors.append(f'round file: rounds is no integer from 1 to {MAX_LAUNCH_ROUNDS}')
    if 'targets' in data:
        targets = data['targets']
        if not isinstance(targets, list) or not 1 <= len(targets) <= MAX_ROUND_TARGETS:
            errors.append(f'round file: targets is no list of 1 to {MAX_ROUND_TARGETS} target names')
        else:
            bad = [index for index, name in enumerate(targets)
                   if not isinstance(name, str) or not TARGET_NAME.match(name)]
            errors += [f'round file: targets[{index}] is no target name ({TARGET_NAME.pattern})' for index in bad]
            if not bad and len(set(targets)) != len(targets):
                errors.append('round file: targets holds a target name 2 times')
    if 'probes' in data:
        errors += check_probes(data['probes'], root)
    if 'tolerance' in data:
        value = data['tolerance']
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            errors.append('round file: tolerance is no number from 0 to 1')
    return errors


def hash_text(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def williams_rows(count):
    """The rows of the Williams square of count labels 0 to count - 1: first row w = 0, 1, count - 1, 2, count - 2 and
    so on; row i holds (v + i) % count for each v of w."""
    first, low, high = [0], 1, count - 1
    while len(first) < count:
        first.append(low)
        low += 1
        if len(first) < count:
            first.append(high)
            high -= 1
    return [[(value + index) % count for value in first] for index in range(count)]


def boundary_holds(rows, previous_last):
    """True when no row starts with the last target of the row before it and the first row does not start with
    previous_last."""
    if previous_last is not None and rows[0][0] == previous_last:
        return False
    return all(rows[index][0] != rows[index - 1][-1] for index in range(1, len(rows)))


def latin_order(names, seed, block, row, previous_last=None):
    """The order of round row of block block of the Latin square of the target names names from the seed seed: the
    result (order, boundary_rule). The square is a Williams square of the sorted names (williams_rows). For an even
    count n, b is the block. For an odd count n, b is block // 2, and an odd block takes each row in reverse (the
    mirror square). The labels: the names in the order of sha256(f'{seed}:{b}:label:{name}'). The row order: the rows
    in the order of sha256(f'{seed}:{b}:row:{t}:{i}') for the try t from 0 to ROW_TRIES - 1; the first try that passes
    boundary_holds with previous_last gives the order and boundary_rule true; else try 0 and boundary_rule false.
    previous_last is the last target of the round before row 0 of the block: each call for one block takes the same
    value, so each row of the block comes from the same square."""
    names = sorted(names)
    count = len(names)
    if not count or not isinstance(row, int) or not 0 <= row < count or not isinstance(block, int) or block < 0:
        raise ValueError(f'latin_order: no row {row} of block {block} for {count} names')
    b, mirror = (block // 2, block % 2 == 1) if count % 2 else (block, False)
    labels = sorted(names, key=lambda name: hash_text(f'{seed}:{b}:label:{name}'))
    square = [[labels[value] for value in (values[::-1] if mirror else values)] for values in williams_rows(count)]
    first = None
    for attempt in range(ROW_TRIES):
        rows = [square[index] for index in sorted(range(count),
                                                  key=lambda index: hash_text(f'{seed}:{b}:row:{attempt}:{index}'))]
        first = first or rows
        if boundary_holds(rows, previous_last):
            return list(rows[row]), True
    return list(first[row]), False


def round_folder(rdir, number):
    return Path(rdir) / f'round-{number}'


def read_records(path, what):
    """The lines of a JSON lines file of the round folder (read_jsonl). Refusal for a line with no JSON."""
    try:
        return read_jsonl(path)
    except json.JSONDecodeError as error:
        raise Refusal([f'{what} {path}:{error.lineno}: no JSON ({error.msg})']) from None


def write_round(rdir, rounds):
    """Write RDIR/rounds.jsonl with the records rounds and RDIR/round-N/round.json of the last record."""
    write_jsonl(Path(rdir) / ROUNDS_FILE, rounds)
    write_json(round_folder(rdir, rounds[-1]['round']) / ROUND_FILE, rounds[-1])


def open_position(record, progress):
    """The first position (from 1) of the round record without a line of progress, else null."""
    done = {line.get('position') for line in progress}
    return next((position for position in range(1, len(record['order']) + 1) if position not in done), None)


def head_commit(root):
    head = git(root, 'rev-parse', '--verify', '-q', 'HEAD^{commit}')
    return head.stdout.strip() if head.returncode == 0 else None


def new_round(root, rounds, data):
    """The record of the next round: the next row of the block of the round before when the seed and the sorted
    targets equal its values and the block holds a row more; else row 0 of the next block. A changed seed or a changed
    set of targets starts the next even block, so the square and its mirror of an odd count of targets stay a pair."""
    targets = sorted(data['targets'])
    previous = rounds[-1] if rounds else None
    same = previous is not None and previous['seed'] == data['seed'] and previous['targets'] == targets
    if same and previous['row'] + 1 < len(targets):
        block, row = previous['block'], previous['row'] + 1
    elif previous is None:
        block, row = 0, 0
    else:
        block, row = previous['block'] + 1, 0
        if not same:
            block += block % 2
    # The last target of the round before row 0 of the block: each row of a block takes the same value.
    start = next((index for index, record in enumerate(rounds) if record['block'] == block), len(rounds))
    previous_last = rounds[start - 1]['order'][-1] if start else None
    order, boundary_rule = latin_order(targets, data['seed'], block, row, previous_last)
    return dict(round=len(rounds) + 1, launch=data['launch'], seed=data['seed'], block=block, row=row,
                targets=targets, order=order, boundary_rule=boundary_rule, commit=head_commit(root),
                fingerprint=tests_fingerprint(root), start=now(), end=None, check=None, start_tests=None)


def round_start_tests(root, rdir, record):
    """The full test suite at the start of a round (module text): the test record in RDIR/round-N/start-tests.json. The
    record comes from a stored result of the suite for the key fingerprint of the round record in RDIR/measure-cache/
    (tests_reusable), else from 1 run of the suite (output RDIR/round-N/start-tests.txt), which also goes into the
    store. The cleanup of an iteration removes no file of a round folder. Result: the path of the file, or None without
    a fingerprint or without the line Ran N tests (the cause goes to the error output)."""
    fingerprint = record.get('fingerprint')
    if not fingerprint:
        print(f'round {record["round"]}: no content fingerprint (Git not available); the command runs no test suite',
              file=sys.stderr)
        return None
    folder = round_folder(rdir, record['round'])
    path = Path(rdir) / MEASURE_CACHE / f'tests-{tests_key(fingerprint, "suite")}.json'
    stored = stored_value(path)
    if stored is None or not tests_reusable(stored.get('tests')):
        output = folder / START_TESTS
        try:
            value = dict(test_measures(root, output, test_command('suite')), scope='suite')
        except (OSError, ValueError, ProcessLimit) as error:
            print(f'round {record["round"]}: the test suite gave no result ({error}); output {output}', file=sys.stderr)
            return None
        stored = dict(fingerprint=fingerprint, scope='suite', kb=None, tests=value, at=now())
        write_json(path, stored)
    write_json(folder / START_TESTS_RECORD, stored)
    return str(folder / START_TESTS_RECORD)


def next_line(record, progress):
    """The line of the key next for the round record: iteration with the round, the position, the count of positions,
    the target of the position and the seed, for the first position without a progress line; else round-check."""
    position = open_position(record, progress)
    if position is None:
        return dict(next='round-check', round=record['round'])
    return dict(next='iteration', round=record['round'], position=position, of=len(record['order']),
                target=record['order'][position - 1], seed=record['seed'])


def report_of_iteration(path):
    """The measures, the finding counts and the proposals of the report.json of an iteration; null values without the
    file."""
    report = read_json_file(path) if path else None
    if not isinstance(report, dict):
        return dict(measures=None, findings=None, proposals=None)
    findings = report.get('findings') or {}
    return dict(measures=report.get('measures'),
                findings={key: len(value) for key, value in findings.items() if isinstance(value, list)},
                proposals=(report.get('changes_and_proposals') or {}).get('proposals'))


def round_report(root, rdir, number):
    """Write RDIR/round-N/report.json and report.md of round number: the round, the launch, the seed, the block, the
    row, boundary_rule, the order, the commits at the start and at the end, the check and per position the target,
    the status, the knowledge base, the folder, the iteration, the path of its report and the measures, finding counts
    and proposals of its report.json. Result: the paths of both files."""
    folder = round_folder(rdir, number)
    record = read_json(folder / ROUND_FILE, 'round record')
    progress = {line.get('position'): line for line in read_records(folder / PROGRESS_FILE, 'progress file')}
    positions = []
    for position, target in enumerate(record['order'], 1):
        line = progress.get(position) or {}
        positions.append(dict(position=position, target=target, status=line.get('status'), kb=line.get('kb'),
                              out=line.get('out'), iteration=line.get('iteration'), report=line.get('report'),
                              reason=line.get('reason'), **report_of_iteration(line.get('report'))))
    report = dict(round=record['round'], launch=record['launch'], seed=record['seed'], block=record['block'],
                  row=record['row'], boundary_rule=record['boundary_rule'], order=record['order'],
                  commit_at_start=record.get('commit'), commit_at_end=head_commit(root), start=record.get('start'),
                  end=record.get('end'), check=record.get('check'), positions=positions,
                  generalization=generalization_summary(folder / GENERALIZATION_DIR / GENERALIZATION_FILE))
    write_json(folder / ROUND_REPORT_FILE, report)
    lines = [f'# Report of round {report["round"]}', '', '## 1. Identity', '']
    lines += [f'- `{key}`: {report_value(report[key])}' for key in ('round', 'launch', 'seed', 'block', 'row',
                                                                     'boundary_rule', 'order', 'commit_at_start',
                                                                     'commit_at_end', 'start', 'end', 'check')]
    lines += ['', '## 2. Positions', '']
    for entry in positions:
        lines += [f'### Position {entry["position"]}: {entry["target"]}', '']
        lines += [f'- `{key}`: {report_value(value)}' for key, value in entry.items()
                  if key not in ('position', 'target')]
        lines.append('')
    summary = report['generalization']
    lines += ['## 3. Generalization check', '']
    if summary is None:
        lines += ['- `status`: no record of the command round-check', '']
    else:
        lines += [f'- `{key}`: {report_value(summary[key])}' for key in ('status', 'file', 'tolerance',
                                                                          'generic_changes', 'foreign_changes',
                                                                          'scorer', 'reverted', 'proposals')]
        lines.append('')
        for check in summary['checks']:
            lines += [f'### Check {check["check"]}', '']
            lines += [f'- `{key}`: {report_value(value)}' for key, value in check.items() if key != 'check']
            lines.append('')
    (folder / ROUND_REPORT_TEXT).write_text('\n'.join(lines), encoding='utf-8')
    return dict(report_json=str(folder / ROUND_REPORT_FILE), report=str(folder / ROUND_REPORT_TEXT))


def report_tests(tests):
    """The test comparison of a check for the report: the record without the outcome of each test, which stays in
    generalization.json."""
    if not isinstance(tests, dict):
        return tests
    return {key: {name: number for name, number in value.items() if name not in ('outcomes', 'failed')}
            if key in ('before', 'after') and isinstance(value, dict) else value for key, value in tests.items()}


def generalization_summary(path):
    """The summary of the file generalization.json of the command round-check for the report of a round: the status,
    the file, the tolerance, the generic changes (commit and subject), the reverted changes, the proposals and per
    check the sides (commit, code fingerprint, reused_from), the status of each probe set, the test counts and the
    status. None without the file."""
    state = read_json_file(path)
    if not isinstance(state, dict):
        return None
    checks = [dict(check=check.get('check'), status=check.get('status'), sides=check.get('sides'),
                   probes={name: result.get('status') for name, result in (check.get('probe_results') or {}).items()},
                   tests=report_tests(check.get('tests')), without_result=check.get('without_result', []),
                   scorer_changed=check.get('scorer_files', []),
                   reverted=check.get('reverted'))
              for check in state.get('checks') or []]
    return dict(status=state.get('status'), file=str(path), tolerance=state.get('tolerance'),
                generic_changes=[dict(commit=change['commit'], subject=change['subject'],
                                      reverted=change.get('reverted'))
                                 for change in state.get('generic_changes') or []],
                foreign_changes=state.get('foreign_changes', []), scorer=state.get('scorer'),
                reverted=state.get('reverted'), proposals=state.get('proposals'), checks=checks)


def round_counts(data, config):
    """The maximum agent count of a launch: the rounds of the launch times the targets times the sum of the values of
    agents_per_step times the round count of a step."""
    per_round = sum(config['agents_per_step'].values())
    return dict(agents=data['rounds'] * len(data['targets']) * per_round * ROUNDS, rounds=data['rounds'],
                targets=len(data['targets']), agents_per_round=per_round)


def round_state(root, rdir, data, skip=None, close=None):
    """Command round (module text) after the checks: the actions of --close, of a new round and of --skip, then the
    line of the key next. Refusal for --close or --skip without a position to close or to skip, and for a launch below
    the launch of an earlier round."""
    rounds = read_records(Path(rdir) / ROUNDS_FILE, 'rounds file')
    last = rounds[-1] if rounds else None
    if last is not None and data['launch'] < max(record['launch'] for record in rounds):
        raise Refusal([f'round file: launch {data["launch"]} is below the launch of round {last["round"]}; a new '
                       f'launch needs a higher value of the key launch'])
    if close is not None:
        if last is None or last.get('check') is not None:
            raise Refusal(['--close: the round folder holds no open round'])
        if open_position(last, read_records(round_folder(rdir, last['round']) / PROGRESS_FILE, 'progress file')):
            raise Refusal([f'--close: round {last["round"]} holds a position without a progress line'])
        last.update(check=dict(status='not run', reason=close), end=now())
        write_round(rdir, rounds)
        round_report(root, rdir, last['round'])
    if last is None or last.get('check') is not None:
        count = sum(1 for record in rounds if record['launch'] == data['launch'])
        if count >= data['rounds']:
            if skip is not None:
                raise Refusal(['--skip: the launch is complete; the round folder holds no open round'])
            return dict(next='launch-complete', launch=data['launch'], rounds=count)
        last = new_round(root, rounds, data)
        rounds.append(last)
        write_round(rdir, rounds)
        last['start_tests'] = round_start_tests(root, rdir, last)
        write_round(rdir, rounds)
    progress_path = round_folder(rdir, last['round']) / PROGRESS_FILE
    progress = read_records(progress_path, 'progress file')
    if skip is not None:
        position = open_position(last, progress)
        if position is None:
            raise Refusal([f'--skip: round {last["round"]} holds no position without a progress line'])
        progress.append(dict(position=position, target=last['order'][position - 1], status='skipped', kb=None,
                             out=None, iteration=None, report=None, reason=skip, at=now()))
        write_jsonl(progress_path, progress)
    return next_line(last, progress)


def main_round(argv, root):
    """Command round: uv run python -B kb/improve.py round --round-file FILE --run-config FILE --out RDIR
    [--skip TEXT | --close TEXT]."""
    parser = argparse.ArgumentParser(prog='improve.py round', description='Rounds of the improvement loop '
                                     '(section "Rounds" of kb/IMPROVEMENT-LOOP.md).')
    parser.add_argument('--round-file', type=Path, required=True, metavar='FILE', help='round file')
    parser.add_argument('--run-config', type=Path, required=True, metavar='FILE', help='run configuration')
    parser.add_argument('--out', type=Path, required=True, metavar='RDIR',
                        help='round folder under tmp/ or _local/ that Git ignores')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--skip', metavar='TEXT', help='write the progress line skipped for the current position')
    group.add_argument('--close', metavar='TEXT', help='close the round with the check status not run')
    a = parser.parse_args(argv)
    try:
        rdir = out_dir(root, a.out)
        a.round_file, a.run_config = argument_file(root, a.round_file), argument_file(root, a.run_config)
        data = read_json(a.round_file, 'round file')
        config = read_json(a.run_config, 'run configuration')
        errors = check_round_file(data, root) + check_run_config(config)
        if errors:
            raise Refusal(errors)
        counts = round_counts(data, config)
        report_running(rdir)
        print(f'maximum agent count: {counts["agents"]} ({counts["rounds"]} rounds x {counts["targets"]} targets x '
              f'{counts["agents_per_round"]} agents per step round x {ROUNDS} step rounds); round count: {ROUNDS} '
              f'per step (one work round, one review, one fix)')
        with only_call(rdir), child_context(folder=rdir, limits=config.get('time_limits') or {}, step='round'):
            line = round_state(root, rdir, data, a.skip, a.close)
    except Refusal as refusal:
        print('\n'.join(refusal.messages), file=sys.stderr)
        return 2
    print(paths.dumps(line, ensure_ascii=False, sort_keys=True))
    return 0


def round_position(root, data, out):
    """The position of the iteration of a round (key round of the iteration file): dict(rdir, round, seed, position,
    positions, target), or dict(finished=True, ...) when the last round holds the progress line done of the target
    name with the folder out. Refusal without an open round and for a target name that is not the target of the first
    position without a progress line. A refusal text names only the target name of the call."""
    name = data['iterations'][0]['target_name']
    rdir = out_dir(root, data['round']['dir'])
    rounds = read_records(rdir / ROUNDS_FILE, 'rounds file')
    last = rounds[-1] if rounds else None
    progress = read_records(round_folder(rdir, last['round']) / PROGRESS_FILE, 'progress file') if last else []
    if any(line.get('target') == name and line.get('status') == 'done' and line.get('out')
           and paths.local(line['out']) == Path(out)
           for line in progress):
        return dict(finished=True, rdir=rdir, round=last['round'], target=name)
    if last is None or last.get('check') is not None:
        raise Refusal([f'target {name}: the round folder {rdir} holds no open round; call the command round'])
    position = open_position(last, progress)
    if position is None or last['order'][position - 1] != name:
        raise Refusal([f'target {name}: the target is not the next target of round {last["round"]}; call the '
                       f'command round'])
    return dict(rdir=rdir, round=last['round'], seed=last['seed'], position=position, positions=len(last['order']),
                target=name)


def finish_position(position, entry, out, iteration):
    """Append the progress line done of the position of a round after a run with the exit code 0."""
    path = round_folder(position['rdir'], position['round']) / PROGRESS_FILE
    progress = read_jsonl(path)
    if any(line.get('position') == position['position'] for line in progress):
        return
    progress.append(dict(position=position['position'], target=position['target'], status='done', kb=entry['kb'],
                         out=str(out), iteration=iteration,
                         report=str(Path(out) / f'iteration-{iteration}' / REPORT_FILE), reason=None, at=now()))
    write_jsonl(path, progress)


# Generalization check of a round: command round-check (section "Benchmark knowledge base" of kb/IMPROVEMENT-LOOP.md)
ROUND_CHECKS = 3
MAX_PROBE_SOURCES = 5
PROBE_KEYS = ('name', 'kb', 'sources')
GENERALIZATION_DIR = 'generalization'
BUILDS_FILE = 'builds.json'
END_WAIT_FILE = 'end-wait.json'
PROBE_PROFILE = 'profile.json'
NO_GENERIC_CHANGE = 'no generic change'
ROUND_CHECK_WAIT = 3  # exit code of round-check while a probe build waits
ROUND_REVIEW = 'to-review.md'
ROUND_REVERT = re.compile(r'^revert\([^)]*\): round (\d+), ' + re.escape(GENERALIZATION_REASON) + r', (.*)$')


def check_probes(value, root):
    """The refusal texts of the key probes of the round file: a list of probe sets, each a JSON object with the keys
    name (a target name, different in each probe set), kb (a folder of the repository root with a file kb.json) and
    sources (1 to MAX_PROBE_SOURCES different identifiers of the file sources.jsonl of the folder kb)."""
    if not isinstance(value, list):
        return ['round file: probes is no list of probe sets']
    errors, names = [], set()
    for index, probe in enumerate(value):
        at = f'round file: probes[{index}]'
        if not isinstance(probe, dict):
            errors.append(f'{at}: no JSON object')
            continue
        errors += [f'{at}: key {key} unknown' for key in probe if key not in PROBE_KEYS]
        errors += [f'{at}: key {key} missing' for key in PROBE_KEYS if key not in probe]
        name = probe.get('name')
        if 'name' in probe and (not isinstance(name, str) or not TARGET_NAME.match(name)):
            errors.append(f'{at}: name is no target name ({TARGET_NAME.pattern})')
        elif name in names:
            errors.append(f'{at}: the name {name} names 2 probe sets')
        names.add(name if isinstance(name, str) else None)
        ids = None
        if 'kb' in probe:
            kb = probe['kb']
            folder = repo_path(root, kb) if isinstance(kb, str) and kb else None
            inside = folder is not None and folder.resolve().is_relative_to(Path(root).resolve())
            if not inside or not (folder / 'kb.json').is_file():
                errors.append(f'{at}: kb {kb} is no folder of the repository with a file kb.json')
            else:
                try:
                    ids = source_ids(folder)
                except Refusal as refusal:
                    errors += [f'{at}: {message}' for message in refusal.messages]
        if 'sources' in probe:
            sources = probe['sources']
            if (not text_list(sources) or not 1 <= len(sources) <= MAX_PROBE_SOURCES
                    or len(set(sources)) != len(sources)):
                errors.append(f'{at}: sources is no list of 1 to {MAX_PROBE_SOURCES} different source identifiers')
            elif ids is not None:
                errors += [f'{at}: source {source} is no identifier of {probe["kb"]}/sources.jsonl'
                           for source in sources if source not in ids]
    return errors


def code_fingerprint(root, commit):
    """The code fingerprint of the commit commit: the SHA-256 of the lines of git ls-tree -r COMMIT without the lines
    of the files .sqlite3. ValueError for a failed git command."""
    listed = git(root, 'ls-tree', '-r', commit)
    if listed.returncode != 0:
        raise ValueError(f'git ls-tree -r {commit}: {listed.stderr.strip()}')
    lines = [line for line in listed.stdout.splitlines() if not line.split('\t', 1)[-1].endswith('.sqlite3')]
    return hash_text('\n'.join(lines))


def commit_files(root, commit):
    """The files that the commit commit changes (git diff-tree), sorted."""
    listed = git(root, 'diff-tree', '--no-commit-id', '--name-only', '-r', '-z', '--root', commit)
    if listed.returncode != 0:
        raise ValueError(f'git diff-tree {commit}: {listed.stderr.strip()}')
    return sorted(name for name in listed.stdout.split('\0') if name)


def own_commits(rdir):
    """The commits of the loop in the records of each round of RDIR: changes/K.result.json of step builder-change and
    P-K.apply.json of the command apply, with the status applied, in the folders DIR of the progress files (key out),
    and P-K.apply.json in the proposal folders of the rounds. Result: (commit to the path of its record, the commits of
    changes that the check of one iteration took back, with their revert commits)."""
    records, withdrawn, files = {}, set(), []
    for folder in sorted(Path(rdir).glob('round-*')):
        files += sorted((folder / 'proposals').glob('*.apply.json'))
        for line in read_records(folder / PROGRESS_FILE, 'progress file'):
            if line.get('out'):
                out = paths.local(line['out'])
                files += sorted(out.glob('iteration-*/builder-change/changes/*.result.json'))
                files += sorted(out.glob('iteration-*/proposals/*.apply.json'))
    for path in files:
        value = stored_value(path) or {}
        if value.get('status') == 'applied' and value.get('commit'):
            records.setdefault(value['commit'], str(path))
        elif value.get('commit') and value.get('revert_commit'):
            withdrawn |= {value['commit'], value['revert_commit']}
    return records, withdrawn


def split_changes(changes, rdir):
    """The lists (own, foreign) of generic changes: a change that a record of own_commits names gets the key record;
    each other change is foreign, and the command reverts no foreign change."""
    records, withdrawn = own_commits(rdir)
    own, foreign = [], []
    for change in changes:
        if change['commit'] in records:
            own.append(dict(change, record=records[change['commit']]))
        elif change.get('reverted'):
            own.append(change)
        elif change['commit'] not in withdrawn:
            foreign.append({key: change[key] for key in ('commit', 'subject', 'files', 'generic_files')})
    return own, foreign


def foreign_text(state):
    return ', '.join(f'`{change["commit"][:12]}` {change["subject"]} ({", ".join(change["files"])})'
                     for change in state['foreign_changes'])


def generic_changes(root, start, number):
    """The generic changes of round number: the commits of git rev-list --reverse START..HEAD that change a file whose
    path_scope is None, oldest first. Code skips each change that a later commit reverts, and this revert commit: the
    commit has the message of a revert (public_change_message) and holds the reverse diff of the change (commit_of_patch).
    A revert commit of an earlier version has the message revert(SCOPE): round N, the generalization check failed, SUBJECT.
    For round N, code skips it and the newest earlier commit with the subject SUBJECT. Code compares SUBJECT with the title
    of message_parts of the subject of the earlier commit, without its final full stop.
    Result: one record per change (commit, subject, files, generic_files)."""
    listed = git(root, 'rev-list', '--reverse', f'{start}..HEAD' if start else 'HEAD')
    if listed.returncode != 0:
        raise ValueError(f'git rev-list: {listed.stderr.strip()}')
    folders = kb_folders(root)
    changes = []
    for commit in listed.stdout.split():
        subject = git(root, 'log', '-1', '--format=%s', commit).stdout.strip()
        match = ROUND_REVERT.match(subject)
        if match and int(match.group(1)) == number:
            reverted = next((change for change in reversed(changes)
                             if message_parts([], change['subject'])[1] == match.group(2)), None)
            if reverted is not None:
                changes.remove(reverted)
            continue
        files = commit_files(root, commit)
        generic = [name for name in files if path_scope(root, name, folders) is None]
        if generic:
            changes.append(dict(commit=commit, subject=subject, files=files, generic_files=generic, reverted=False,
                                revert_commit=None, proposal=None, revert_error=None))
    subjects, skipped = {change['subject'] for change in changes}, set()
    for change in reversed(changes):        # Two equal changes: the newest one belongs to the newest revert.
        commit, files = change['commit'], change['files']
        try:
            message = public_change_message(reverting=True, files=files)
        except commit_service.Refused:      # No revert of the loop has a message for this file name, so the change stays.
            continue
        if commit in skipped or message.splitlines()[0] not in subjects:
            continue
        with tempfile.TemporaryDirectory() as folder:
            patch = Path(folder) / 'reverse.patch'
            made = git(root, 'diff', '--binary', f'--output={patch}', commit, f'{commit}^', '--', *files)
            revert = commit_of_patch(root, patch, files, message, commit, skipped) if made.returncode == 0 else None
        if revert:
            skipped |= {commit, revert}
    return [change for change in changes if change['commit'] not in skipped]


def read_builds(path):
    """The content of a file builds.json. Each build entry gets the local paths of its database and its build folder."""
    value = read_json_file(path)
    if not isinstance(value, dict):
        return dict(builds=[], sides={})
    for entry in [*(value.get('builds') or []),
                  *(entry for side in (value.get('sides') or {}).values() for entry in side.get('builds') or [])]:
        entry.update({key: str(paths.local(entry[key])) for key in ('db', 'build') if entry.get(key)})
    return value


def build_status(entry):
    """The key status of the build state file of the probe build entry, or None without the file."""
    state = read_json_file(entry['state']) if entry and entry.get('state') else None
    return state.get('status') if isinstance(state, dict) else None


def reusable_side(rdir, fingerprint, probes_sha):
    """The side record of an earlier check of a round of RDIR with the code fingerprint fingerprint, the SHA-256 of
    the key probes probes_sha and each probe build complete, else None. Result: the side record with the key
    reused_from (the file builds.json of the earlier check)."""
    for path in sorted(Path(rdir).glob(f'round-*/{GENERALIZATION_DIR}/check-*/{BUILDS_FILE}')):
        sides = read_builds(path).get('sides') or {}
        for record in sides.values():
            if (record.get('code_fingerprint') == fingerprint and record.get('probes_sha') == probes_sha
                    and record.get('builds')
                    and all(build_status(entry) == 'complete' for entry in record['builds'])):
                return dict(record, reused_from=record.get('reused_from') or str(path))
    return None


def tracked_kb_files(root, commit, kb):
    """The tracked files of the knowledge base folder kb (relative to root) in the commit commit, without the files
    .sqlite3."""
    listed = git(root, 'ls-tree', '-r', '--name-only', '-z', commit, '--', kb)
    if listed.returncode != 0:
        raise ValueError(f'git ls-tree {commit} -- {kb}: {listed.stderr.strip()}')
    return [name for name in listed.stdout.split('\0') if name and not name.endswith('.sqlite3')]


def probe_kb(root, probe):
    """The knowledge base folder of the probe set probe, relative to root."""
    return repo_path(root, probe['kb']).resolve().relative_to(Path(root).resolve())


def probe_sources(root, probe):
    """The entries of the sources of the probe set probe in the file sources.jsonl of its knowledge base folder in the
    working tree of root, in the order of the key sources: each entry with the absolute path of its source file and
    extraction null."""
    folder = Path(root) / probe_kb(root, probe)
    entries = {}
    for line in (folder / 'sources.jsonl').read_text(encoding='utf-8').splitlines():
        if line.strip():
            entry = json.loads(line)
            if isinstance(entry, dict) and entry.get('id'):
                entries[entry['id']] = entry
    result = []
    for source in probe['sources']:
        if source not in entries:
            raise ValueError(f'probe set {probe["name"]}: source {source} is no entry of {folder / "sources.jsonl"}')
        path = Path(entries[source].get('path') or '')
        result.append(dict(entries[source], path=str(path if path.is_absolute() else (folder / path).resolve()),
                           extraction=None))
    return result


# Option of the mode of build step language-check (kb/build.py --language-check).
LANGUAGE_CHECK_OPTION = '--language-check'
EXTRACTIONS_OPTION = '--extractions'


def prepare_probe(root, commit, tree, folder, probe, side):
    """Prepare the probe build of the probe set probe for one side: the folder FOLDER/kb with the tracked files of the
    knowledge base folder of the copy tree without the files .sqlite3, kb.json without the key extractions and
    sources.jsonl with the entries of probe_sources. Result: the build entry (side, probe, tree, command, db, build,
    state, output)."""
    folder = Path(folder)
    if folder.exists():
        aside = folder.parent / 'moved-aside' / f'{folder.name}-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")}'
        aside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(aside))
    kb = probe_kb(root, probe)
    target = folder / 'kb'
    target.mkdir(parents=True)
    for name in tracked_kb_files(root, commit, str(kb)):
        relative = Path(name).relative_to(kb)
        (target / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(tree) / name, target / relative)
    kb_json = Path(tree) / kb / 'kb.json'
    config = read_json(kb_json if kb_json.is_file() else Path(root) / kb / 'kb.json', 'kb.json')
    config.pop('extractions', None)
    # Both files keep their absolute paths: a source list starts a relative path at its own folder, and expands no `~`.
    (target / 'kb.json').write_text(json.dumps(config, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    (target / 'sources.jsonl').write_text(''.join(json.dumps(entry, ensure_ascii=False, sort_keys=True) + '\n'
                                                 for entry in probe_sources(root, probe)), encoding='utf-8')
    build_out = folder / 'build'
    script = Path(tree) / 'kb' / 'build.py'
    command = [sys.executable, '-B', str(script), '--db', str(target / 'kb.sqlite3'),
               '--source-list', str(target / 'sources.jsonl'), '--out', str(build_out), '--max-ocr-agents', '1']
    script_text = script.read_text(encoding='utf-8') if script.is_file() else ''
    if EXTRACTIONS_OPTION in script_text:
        # The copies of the Docling extractions stay in the probe folder, not in the default folder
        # $PWD/_local/sources/NAME of kb/extract.py kb_extractions. The kb/build.py of an earlier commit has no option.
        command += [EXTRACTIONS_OPTION, str(folder / 'extractions')]
    if LANGUAGE_CHECK_OPTION in script_text:
        # A probe build has no user: mode log with a result that is not sure for each source without a language
        # (kb/build.py unsure_language_results). The kb/build.py of an earlier commit has no step language-check.
        command += [LANGUAGE_CHECK_OPTION, 'log']
        build.unsure_language_results(build_out, target / 'sources.jsonl')
    return dict(side=side, probe=probe['name'], tree=str(tree), command=command, db=str(target / 'kb.sqlite3'),
                build=str(build_out), state=str(build_out / build.STATE_FILE), output=str(folder / 'build.txt'),
                returncode=None)


def run_probe_build(entry, root):
    """Run the build command of the probe build entry 1 time from the repository root and write its output into the
    file of the key output. Result: the exit code."""
    return run_child(entry['command'], root, output=entry['output'], kind='build').returncode


def make_side(root, rdir, check_folder, side, commit, probes, probes_sha):
    """The side record of side side (before or after) on the commit commit: the commit, code_fingerprint, probes_sha,
    reused_from and the build entries. A side takes the build entries of an earlier side with the same code
    fingerprint, the same probes_sha and each build complete (reusable_side). Else the command copies the tracked files
    of the commit to CHECK/trees/SIDE (copy_tracked), prepares each probe set (prepare_probe) and runs each build
    command 1 time (run_probe_build)."""
    fingerprint = code_fingerprint(root, commit)
    found = reusable_side(rdir, fingerprint, probes_sha)
    if found is not None:
        return dict(side=side, commit=commit, code_fingerprint=fingerprint, probes_sha=probes_sha,
                    reused_from=found['reused_from'], builds=[dict(entry, side=side) for entry in found['builds']])
    tree = Path(check_folder) / 'trees' / side
    if tree.exists():
        shutil.rmtree(tree)
    copy_tracked(root, tree, commit)
    builds = [prepare_probe(root, commit, tree, Path(check_folder) / side / probe['name'], probe, side)
              for probe in probes]
    for entry in builds:
        entry['returncode'] = run_probe_build(entry, root)
    return dict(side=side, commit=commit, code_fingerprint=fingerprint, probes_sha=probes_sha, reused_from=None,
                builds=builds)


def prepare_check(root, rdir, state, number):
    """Prepare check number of the generalization check of a round: the side before (the commit of the round start,
    made only in check 1; a later check takes the side before of check 1) and the side after (HEAD). Write
    CHECK/builds.json. Result: the check record."""
    folder = Path(state['folder']) / f'check-{number}'
    folder.mkdir(parents=True, exist_ok=True)
    if number == 1:
        before = make_side(root, rdir, folder, 'before', state['start'], state['probes'], state['probes_sha'])
    else:
        first = read_builds(Path(state['checks'][0]['builds']))['sides']['before']
        before = dict(first, reused_from=first.get('reused_from') or state['checks'][0]['builds'])
    after = make_side(root, rdir, folder, 'after', head_commit(root), state['probes'], state['probes_sha'])
    write_json(folder / BUILDS_FILE, dict(round=state['round'], check=number, sides=dict(before=before, after=after),
                                          builds=before['builds'] + after['builds']))
    return dict(check=number, folder=str(folder), builds=str(folder / BUILDS_FILE),
                sides={side: {key: record[key] for key in ('commit', 'code_fingerprint', 'reused_from')}
                       for side, record in (('before', before), ('after', after))},
                probe_results={}, tests=None, status=None, reverted=[], at=now())


def waiting_builds(check):
    """The probe builds of the check whose build state has another status than complete."""
    return [dict(side=entry['side'], probe=entry['probe'], status=build_status(entry), state=entry['state'],
                 command=entry['command']) for entry in read_builds(check['builds'])['builds']
            if build_status(entry) != 'complete']


def probe_profile(root, entry, probe, path):
    """Write the profile file path of kb/benchmark.py run for the probe build entry: name, targets (the source files of
    the probe set), domain (kb.json of the knowledge base folder), db, agents false and the key maps when the map index
    BUILD/spans/maps/_index.json exists."""
    config = read_json_file(Path(entry['db']).parent / 'kb.json') or {}
    profile = dict(name=probe['name'], targets=[source['path'] for source in probe_sources(root, probe)],
                   db=entry['db'], agents=False)
    if config.get('domain'):
        profile['domain'] = config['domain']
    index = Path(entry['build']) / 'spans' / 'maps' / '_index.json'
    if index.is_file():
        profile['maps'] = dict(index=str(index), source_dir=entry['build'])
    write_json(path, profile)
    return path


def run_probe_benchmark(root, profile, out, db, scorer=None):
    """Run kb/benchmark.py run (the file scorer, else BENCHMARK of the repository root) with --profile profile, --db db, --out out and
    --no-agents, and write its output into OUT/benchmark.txt. Result: command, returncode, output."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, '-B', str(scorer or BENCHMARK), 'run', '--profile', str(profile), '--db', str(db), '--out',
               str(out), '--no-agents']
    done = run_child(command, root, output=out / 'benchmark.txt', kind='benchmark')
    return dict(command=command, returncode=done.returncode, output=str(out / 'benchmark.txt'))


def round_scorer(root, state):
    """The measure code of a round check: kb/benchmark.py in G/scorer, a copy of the tracked files of the commit of the
    round start (copy_tracked). The key scorer of the state follows the complete copy, so a call after a stop makes the
    copy again. A start commit without this file gives BENCHMARK. Result: the path."""
    folder = Path(state['folder']) / 'scorer'
    if not state.get('scorer'):
        if folder.exists():
            shutil.rmtree(folder)
        copy_tracked(root, folder, state['start'])
        state['scorer'] = f'kb/benchmark.py of the commit {state["start"]}' \
            if (folder / 'kb' / 'benchmark.py').is_file() else 'kb/benchmark.py of the running code'
        write_json(state['file'], state)
    path = folder / 'kb' / 'benchmark.py'
    return path if path.is_file() else BENCHMARK


def probe_result(root, check, probe, tolerance, scorer=None):
    """The result of one probe set in the check: status unavailable without 2 complete builds, for a failed benchmark
    run or for a compare without result; else passed or failed from kb/benchmark.py compare --tolerance."""
    entries = {entry['side']: entry for entry in read_builds(check['builds'])['builds']
               if entry['probe'] == probe['name']}
    result = dict(status=UNAVAILABLE, runs={}, compare=None, error=None)
    if any(build_status(entries.get(side)) != 'complete' for side in ('before', 'after')):
        result['error'] = 'the probe set has no complete build on both sides'
        return result
    folders = {}
    for side in ('before', 'after'):
        folder = Path(check['folder']) / side / probe['name']
        folder.mkdir(parents=True, exist_ok=True)
        profile = probe_profile(root, entries[side], probe, folder / PROBE_PROFILE)
        try:
            run = run_probe_benchmark(root, profile, folder / 'benchmark', entries[side]['db'], scorer)
        except Exception as error:
            run = dict(returncode=None, output=None, error=f'{type(error).__name__}: {error}')
        result['runs'][side] = run
        if run.get('returncode') != 0:
            result['error'] = f'{side}: kb/benchmark.py run exit code {run.get("returncode")} ({run.get("output")})'
            return result
        folders[side] = folder / 'benchmark'
    try:
        result['compare'] = compare_runs(folders['before'], folders['after'], tolerance, scorer)
    except Exception as error:
        result['error'] = f'compare: {type(error).__name__}: {error}'
        return result
    passed = result['compare'].get('passed')
    result['status'] = {True: 'passed', False: 'failed'}.get(passed, UNAVAILABLE)
    return result


def round_test_counts(root, rdir, state, check):
    """The test comparison of the check (benchmark.compare_tests): before, the test record of the round start (the file
    of the key start_tests; for a round of an earlier version, the stored result of the full suite for the key
    fingerprint of the round record in RDIR/measure-cache/); after, the full suite on the working tree (tests_result,
    the same store). errors names each side without a record. Result: before, after, moves, the lists of the
    comparison, worse, available (both sides hold counts and no test left the outcome passed) and errors."""
    store = Path(rdir) / MEASURE_CACHE
    stored = stored_value(state['start_tests']) if state.get('start_tests') else None
    if stored is None and state.get('fingerprint'):
        stored = stored_value(store / f'tests-{tests_key(state["fingerprint"], "suite")}.json')
    record = dict(before=test_record((stored or {}).get('tests')), after=None, errors=[])
    if record['before'] is None:
        record['errors'].append(f'before: no test record of the round start (key start_tests: '
                                f'{state.get("start_tests")})')
    output = Path(check['folder']) / 'tests.txt'
    try:
        record['after'] = test_record(tests_result(root, output, store, 'suite', None)[0])
    except (OSError, ValueError, ProcessLimit) as error:
        record['errors'].append(f'after: {type(error).__name__}: {error} (output {output})')
    compared = benchmark.compare_tests(record['before'], record['after'])
    record['moves'] = {entry['code'].split('.')[1]: entry['move'] for entry in compared['counts']}
    record.update({key: compared[key] for key in ('ran', 'newly_failed', 'newly_passed', 'no_longer_passed',
                                                  'identifiers')})
    record['worse'] = bool(compared['worse'])
    record['available'] = not record['errors'] and not compared['unavailable']
    if record['no_longer_passed']:
        record['errors'].append('the tests passed before and did not pass after: ' + ', '.join(
            f'{entry["test"]} ({entry["after"]})' for entry in record['no_longer_passed']))
    if record['identifiers'] == 'not recorded' and not record['errors']:
        record['note'] = 'one record holds no test identifiers: the check compared the counts only'
    return record


def original_change(record):
    """The keys of the change that a record of own_commits applied: finding, finding_keys, tests, cause, evidence,
    target_name, iteration and findings_files (the findings files of the original apply). A record of step
    builder-change gives them from changes/K.json and briefs/K.json, a record P-K.apply.json from its proposal. A file
    that no longer exists gives no key."""
    record = Path(record)
    value = stored_value(record) or {}
    if record.name.endswith('.result.json'):
        number, folder = record.name.split('.')[0], record.parents[1]
        change = stored_value(record.with_name(f'{number}.json')) or {}
        brief = stored_value(folder / 'briefs' / f'{number}.json') or {}
        finding = brief.get('finding') or value.get('finding') or {}
        found = {key: change[key] for key in ('finding', 'tests', 'cause', 'evidence') if key in change}
        if brief.get('kb') and finding.get('check'):
            found['finding_keys'] = [dict(kb=brief['kb'], check=finding['check'], item=finding.get('item'),
                                          cause=finding.get('cause'))]
        return dict(found, target_name=brief.get('target_name'), iteration=brief.get('iteration'),
                    findings_files=[str(folder.parents[1] / 'findings.jsonl')])
    proposal = stored_value(paths.local(value['proposal'])) or {} if value.get('proposal') else {}
    found = {key: proposal[key] for key in ('finding', 'finding_keys', 'tests', 'cause', 'evidence', 'target_name',
                                            'iteration') if key in proposal}
    return dict(found, findings_files=value.get('findings') or [])


def revert_generic_change(root, rdir, state, change, check_number):
    """Revert the generic change change: the reverse diff of its commit (revert_patch on a failure), a commit under
    COMMIT_LOCK with an explicit path list and the message of public_change_message (apply_to_repo).
    Then write the proposal RDIR/round-N/proposals/P-K.json with P-K.patch (the diff of the
    commit, write_proposal: the subject as the reason, the keys of original_change, the tests of the original change and
    the test modules of its files in the key tests, the scope keys).
    Result: the change with the keys reverted, revert_commit and proposal."""
    number, commit, files = state['round'], change['commit'], change['files']
    message = public_change_message(reverting=True, files=files)
    forward = git(root, 'diff', '--binary', f'{commit}^', commit, '--', *files)
    reverse = git(root, 'diff', '--binary', commit, f'{commit}^', '--', *files)
    if reverse.returncode != 0 or not reverse.stdout or forward.returncode != 0:
        raise ValueError(f'git diff of commit {commit}: {reverse.stderr.strip() or "no difference"}')
    patch = Path(state['folder']) / 'reverts' / f'revert-{commit[:12]}.patch'
    patch.parent.mkdir(parents=True, exist_ok=True)
    patch.write_text(reverse.stdout, encoding='utf-8')
    revert = apply_to_repo(root, patch, files, message)
    proposals = round_folder(rdir, number) / 'proposals'
    proposal_number = len(list(proposals.glob('P-*.json'))) + 1 if proposals.is_dir() else 1
    original = original_change(change['record']) if change.get('record') else {}
    record = dict(finding=original.get('finding') or [], tests=original.get('tests') or [], reason=change['subject'],
                  evidence=[*(original.get('evidence') or []), state['file']], cause=original.get('cause'))
    path = write_proposal(proposals, proposal_number, original.get('iteration'), record, files, forward.stdout, None,
                          root, original.get('target_name'), original.get('finding_keys') or [])
    proposal = read_json(path, 'proposal')
    proposal.update(tests=change_tests(root, files, record['tests']), round=number, check=check_number, commit=commit,
                    revert_commit=revert, generic_files=change['generic_files'], record=change.get('record'),
                    findings_files=original.get('findings_files') or [])
    write_json(path, proposal)
    change.update(reverted=True, revert_commit=revert, proposal=str(path), revert_error=None)
    return change


def revert_standing(root, rdir, state, check, count=None):
    """Revert the generic changes that still stand, newest first: count changes, or each change without count. A
    revert that fails goes into RDIR/round-N/to-review.md, and the command goes on with the next change."""
    done = 0
    for change in reversed(state['generic_changes']):
        if change['reverted'] or change.get('revert_error') or (count is not None and done >= count):
            continue
        try:
            revert_generic_change(root, rdir, state, change, check['check'])
            check['reverted'].append(change['commit'])
            state['reverted'].append(dict(commit=change['commit'], revert_commit=change['revert_commit'],
                                          check=check['check']))
            state['proposals'].append(change['proposal'])
            done += 1
        except Exception as error:  # a failure of one revert stops no other revert
            change['revert_error'] = f'{type(error).__name__}: {error}'
            append_review(round_folder(rdir, state['round']) / ROUND_REVIEW,
                          f'Command round-check: revert of commit {change["commit"][:12]}',
                          f'Round {state["round"]}, check {check["check"]}: the revert of commit `{change["commit"]}` '
                          f'failed: {change["revert_error"]}. The change stays. File: `{state["file"]}`.')
        write_json(state['file'], state)
    return done


def finish_round_check(root, rdir, rounds, state, status):
    """End of the command round-check: remove the folders trees, write G/generalization.json with the status, set the
    keys check and end of the round in rounds.jsonl and round.json and write the report of the round."""
    for tree in [*Path(state['folder']).glob('check-*/trees'), *Path(state['folder']).glob('scorer')]:
        shutil.rmtree(tree)
    state.update(status=status, end=now())
    write_json(state['file'], state)
    rounds[-1].update(check=dict(status=status, file=state['file'], checks=len(state['checks']),
                                 reverted=[record['commit'] for record in state['reverted']],
                                 proposals=list(state['proposals'])), end=now())
    write_round(rdir, rounds)
    round_report(root, rdir, state['round'])
    return state


def result_cause(compared):
    """The cause of a compare result without a value for passed."""
    compared = compared or {}
    lost = f'no value on one side: {", ".join(compared["unavailable"])}' if compared.get('unavailable') \
        else 'no measure of M1 to M5 has a value on both sides'
    return '; '.join(compared.get('causes') or [lost])


def round_check(root, rdir, data):
    """Command round-check (module text). Result: (exit code, the JSON value to print)."""
    rounds = read_records(Path(rdir) / ROUNDS_FILE, 'rounds file')
    if not rounds:
        raise Refusal(['round-check: the round folder holds no round; call the command round'])
    last = rounds[-1]
    number = last['round']
    folder = round_folder(rdir, number) / GENERALIZATION_DIR
    if last.get('check') is not None:
        stored = read_json_file(folder / GENERALIZATION_FILE)
        return 0, stored if isinstance(stored, dict) else dict(round=number, check=last['check'])
    if open_position(last, read_records(round_folder(rdir, number) / PROGRESS_FILE, 'progress file')):
        raise Refusal([f'round-check: round {number} holds a position without a progress line'])
    state = read_json_file(folder / GENERALIZATION_FILE)
    if not isinstance(state, dict) or state.get('round') != number:
        probes = data.get('probes') or []
        own, foreign = split_changes(generic_changes(root, last.get('commit'), number), rdir)
        state = dict(round=number, status=None, start=last.get('commit'), fingerprint=last.get('fingerprint'),
                     start_tests=last.get('start_tests'), probes=probes, probes_sha=hash_text(json.dumps(probes, sort_keys=True, ensure_ascii=False)),
                     tolerance=data.get('tolerance', 0), generic_changes=own, foreign_changes=foreign,
                     checks=[], reverted=[], proposals=[], folder=str(folder),
                     file=str(folder / GENERALIZATION_FILE), start_at=now(), end=None)
        write_json(state['file'], state)
    state.update(folder=str(folder), file=str(folder / GENERALIZATION_FILE))
    for check in state['checks']:
        check['folder'] = str(paths.local(check['folder']))
    review = round_folder(rdir, number) / ROUND_REVIEW
    if 'foreign_changes' not in state:
        # A check of an earlier version: its list holds the commits of each writer.
        state['generic_changes'], state['foreign_changes'] = split_changes(state['generic_changes'], rdir)
        write_json(state['file'], state)
    if state['foreign_changes'] and not state.get('foreign_reported'):
        append_review(review, 'Command round-check: generic commits without a record of the loop',
                      f'Round {number}: no record of a builder change and no applied proposal names these commits: '
                      f'{foreign_text(state)}. The command reverts none of them. File: `{state["file"]}`.')
        state['foreign_reported'] = True
        write_json(state['file'], state)
    if not state['generic_changes'] and not state['foreign_changes']:
        return 0, finish_round_check(root, rdir, rounds, state, NO_GENERIC_CHANGE)
    if not state['probes']:
        append_review(review, 'Command round-check: no probe set',
                      f'Round {number}: the round file holds no key probes. The generalization check is unavailable, '
                      f'and the command reverts no change. File: `{state["file"]}`.')
        return 0, finish_round_check(root, rdir, rounds, state, UNAVAILABLE)
    while True:
        check = state['checks'][-1] if state['checks'] else None
        if check is not None and check['status'] == 'failed':
            if not check.get('reverts_done'):
                # A new call after a stop of the process runs the open revert step of the failed check first.
                count = None if check['check'] >= ROUND_CHECKS else (0 if check['reverted'] else 1)
                revert_standing(root, rdir, state, check, count)
                check['reverts_done'] = True
                write_json(state['file'], state)
            if check['check'] >= ROUND_CHECKS or not check['reverted']:
                # Without a revert, a further check has the same input.
                if state['foreign_changes'] and not any(not change['reverted'] for change in state['generic_changes']):
                    append_review(review, f'Command round-check: check {check["check"]} failed with commits of others',
                                  f'Round {number}: no change of the loop stands, and the check failed. A commit '
                                  f'without a record of the loop can be the cause: {foreign_text(state)}. The command '
                                  f'reverts none of them. File: `{state["file"]}`.')
                return 0, finish_round_check(root, rdir, rounds, state, 'failed')
            check = None
        elif check is not None and check['status'] is not None:
            return 0, finish_round_check(root, rdir, rounds, state, check['status'])
        if check is None:
            try:
                check = prepare_check(root, rdir, state, len(state['checks']) + 1)
            except Exception as error:
                append_review(review, 'Command round-check: probe builds not prepared',
                              f'Round {number}, check {len(state["checks"]) + 1}: {type(error).__name__}: {error}. '
                              f'The command reverts no change. File: `{state["file"]}`.')
                return 0, finish_round_check(root, rdir, rounds, state, UNAVAILABLE)
            state['checks'].append(check)
            write_json(state['file'], state)
        waiting = waiting_builds(check)
        if waiting and not (Path(check['folder']) / END_WAIT_FILE).exists():
            return ROUND_CHECK_WAIT, dict(round=number, check=check['check'], waiting=waiting, builds=check['builds'],
                                          end_wait=str(Path(check['folder']) / END_WAIT_FILE))
        try:
            scorer = round_scorer(root, state)
            check['scorer_files'] = scorer_change(root, Path(state['folder']) / 'scorer', state['start'],
                                                  check['sides']['after']['commit'])
        except Exception as error:
            append_review(review, 'Command round-check: no measure code of the round start',
                          f'Round {number}, check {check["check"]}: {type(error).__name__}: {error}. The command '
                          f'reverts no change. File: `{state["file"]}`.')
            return 0, finish_round_check(root, rdir, rounds, state, UNAVAILABLE)
        check['scorer_changed'] = bool(check['scorer_files'])
        if check['scorer_changed']:
            append_review(review, f'Command round-check: check {check["check"]}, the round touches the measure code',
                          f'Round {number}: {scorer_text(check["scorer_files"])}. File: `{state["file"]}`.')
        check['probe_results'] = {probe['name']: probe_result(root, check, probe, state['tolerance'], scorer)
                                  for probe in state['probes']}
        check['tests'] = round_test_counts(root, rdir, state, check)
        statuses = [result['status'] for result in check['probe_results'].values()]
        if 'failed' in statuses or check['tests']['worse']:
            check['status'] = 'failed'
        elif all(status == 'passed' for status in statuses) and check['tests']['available']:
            check['status'] = 'passed'
        else:
            check['status'] = UNAVAILABLE
        check['without_result'] = [f'probe set {name}: {result["error"] or result_cause(result["compare"])}'
                                   for name, result in check['probe_results'].items()
                                   if result['status'] == UNAVAILABLE]
        check['without_result'] += [f'tests, {error}' for error in check['tests']['errors']]
        if check['without_result']:
            append_review(review, f'Command round-check: check {check["check"]} {check["status"]}, parts without a '
                          'result',
                          f'Round {number}: {"; ".join(check["without_result"])}. Status of each probe set: '
                          f'{", ".join(f"{name} {result["status"]}" for name, result in check["probe_results"].items())}'
                          f'.{" The command reverts no change." if check["status"] == UNAVAILABLE else ""} File: '
                          f'`{state["file"]}`.')
        check['end'] = now()
        write_json(state['file'], state)


def main_round_check(argv, root):
    """Command round-check: uv run python -B kb/improve.py round-check --round-file FILE --out RDIR [--run-config FILE]."""
    parser = argparse.ArgumentParser(prog='improve.py round-check', description='Generalization check of a round '
                                     '(section "Benchmark knowledge base" of kb/IMPROVEMENT-LOOP.md).')
    parser.add_argument('--round-file', type=Path, required=True, metavar='FILE', help='round file')
    parser.add_argument('--out', type=Path, required=True, metavar='RDIR',
                        help='round folder under tmp/ or _local/ that Git ignores')
    parser.add_argument('--run-config', type=Path, metavar='FILE', help='run configuration: the command reads its key '
                        'time_limits; without the option the processes have no time limit')
    a = parser.parse_args(argv)
    try:
        rdir = out_dir(root, a.out)
        a.round_file = argument_file(root, a.round_file)
        a.run_config = argument_file(root, a.run_config) if a.run_config else None
        data = read_json(a.round_file, 'round file')
        config = read_json(a.run_config, 'run configuration') if a.run_config else {}
        errors = check_round_file(data, root) + (check_run_config(config) if a.run_config else [])
        if errors:
            raise Refusal(errors)
        report_running(rdir)
        with only_call(rdir), child_context(folder=rdir, limits=config.get('time_limits') or {}, step='round-check'):
            code, value = round_check(root, rdir, data)
    except Refusal as refusal:
        print('\n'.join(refusal.messages), file=sys.stderr)
        return 2
    if code == ROUND_CHECK_WAIT:
        print('round-check: the probe builds wait: ' + ', '.join(f'{entry["side"]}/{entry["probe"]} '
                                                                 f'({entry["status"]})' for entry in value['waiting']),
              file=sys.stderr)
    print(paths.dumps(value, ensure_ascii=False, sort_keys=True))
    return code


def root_option(argv, root):
    """The repository of the option --root before the other words, and the other words. Refusal without a usable folder."""
    if argv[:1] != ['--root'] and not (argv and argv[0].startswith('--root=')):
        return root, argv
    value, rest = (argv[1] if len(argv) > 1 else '', argv[2:]) if argv[0] == '--root' else (argv[0].partition('=')[2], argv[1:])
    if not value or not Path(value).is_dir():
        raise Refusal([f'--root {value}: no folder'])
    root = Path(value).resolve()
    if rest[:1] == ['targets']:
        return root, rest      # The command reads the catalogue only, so it needs no repository.
    try:
        top = git(root, 'rev-parse', '--show-toplevel')
    except OSError as error:
        raise Refusal([f'--root {value}: Git is not available ({error})']) from None
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != root:
        raise Refusal([f'--root {value}: the folder is not the root of a Git repository'])
    return root, rest


def argument_file(root, path):
    """The file of an option: a relative path starts at the working folder, and at root when no such file stands there."""
    path = Path(path)
    return path if path.is_absolute() or path.exists() or not (Path(root) / path).exists() else Path(root) / path


def main_targets(argv, root):
    argparse.ArgumentParser(prog='improve.py targets', description='Print the knowledge bases of the project.').parse_args(argv)
    try:
        found = project_catalog.project_targets(root)
    except (OSError, ValueError) as error:
        print(f'targets: {error}', file=sys.stderr)
        return 2
    print(json.dumps(found, ensure_ascii=False, indent=1))
    return 0


def main(argv=None, root=ROOT, steps=None, env=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        root, argv = root_option(argv, root)
    except Refusal as refusal:
        record_stop(refusal)
        print('\n'.join(refusal.messages), file=sys.stderr)
        return 2
    if argv[:1] == ['targets']:
        return main_targets(argv[1:], root)
    if argv[:1] == ['apply']:
        return main_apply(argv[1:], root)
    if argv[:1] == ['round']:
        return main_round(argv[1:], root)
    if argv[:1] == ['round-check']:
        return main_round_check(argv[1:], root)
    if argv[:1] == ['evidence']:
        return main_evidence(argv[1:], root)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--iteration', type=Path, required=True, metavar='FILE', help='iteration file')
    parser.add_argument('--run-config', type=Path, required=True, metavar='FILE', help='run configuration')
    parser.add_argument('--out', type=Path, required=True, metavar='DIR',
                        help='output folder under tmp/ or _local/ that Git ignores')
    parser.add_argument('--apply-changes', action='store_true', help='set apply_changes to true for the run')
    parser.add_argument(NO_SANDBOX, action='store_true',
                        help='run the tests of a patch without the sandbox, with all rights of the user')
    a = parser.parse_args(argv)
    try:
        out = out_dir(root, a.out)
        with only_call(out):
            return run_files(a, root, out, steps, env)
    except Refusal as refusal:
        record_stop(refusal)
        print('\n'.join(refusal.messages), file=sys.stderr)
        return 2


def run_files(a, root, out, steps, env):
    """Check the files of the options a and run the iterations. The caller holds the lock of the folder out (only_call)."""
    try:
        apply_changes = apply_changes_value(a.apply_changes, env_pairs(None, root) if env is None else env)
        a.iteration, a.run_config = argument_file(root, a.iteration), argument_file(root, a.run_config)
        data = read_json(a.iteration, 'iteration file')
        config = read_json(a.run_config, 'run configuration')
        errors = check_run_config(config) + check_iteration_file(data, root)
        if errors:
            raise Refusal(errors)
        position = round_position(root, data, out) if 'round' in data else None
        if position and position.get('finished'):
            print(f'target {position["target"]}: round {position["round"]} holds the progress line done of the '
                  f'target; the command writes nothing')
            return 0
        options = options_record(a.iteration, a.run_config, apply_changes)
        state = load_state(out, options)
        if position is not None and state.get('complete'):
            # An iteration of a round never takes the complete run of an earlier round with the same options: the
            # current round holds no progress line done of the target name with DIR (round_position).
            state = next_state(state, options)
        errors = tag_errors(root, out, state, data['iterations'])
        if errors:
            raise Refusal(errors)
    except Refusal as refusal:
        write_json(out / 'refusals.json', dict(refusals=refusal.messages, at=now()))
        print('\n'.join(refusal.messages), file=sys.stderr)
        return 2
    write_json(out / 'refusals.json', dict(refusals=[], at=now()))
    counts = max_counts(len(data['iterations']), config)
    print(f'maximum agent count: {counts["agents"]} ({counts["iterations"]} iterations x {counts["agents_per_round"]} '
          f'agents per round x {counts["rounds"]} rounds); round count: {counts["rounds"]} per step '
          f'(one work round, one review, one fix)')
    round_info = None if position is None else dict({key: position[key] for key in ('round', 'seed', 'position',
                                                                                    'positions')},
                                                    rdir=str(position['rdir']))
    report_running(out)
    with child_context(sandbox=not a.no_sandbox):
        code = run(root, out, state, data['iterations'], config, steps, round_info)
    if code == 0 and position is not None:
        finish_position(position, data['iterations'][0], out, state['first_iteration'])
    return code


if __name__ == '__main__':
    sys.exit(main())
