# Improvement loop specification

## List of the gaps

`uv run python -B kb/gaps.py [--kb NAME]` reads the last measure of the loop, the findings and the database of each knowledge base. It lists what is absent in this order: failing competency questions, claims that disagree, a reasoning run that is older than the rules, rules that the reasoner leaves out, failing tests, findings with the state `not fixed`, source locations without a resolution and vocabulary gaps. Each group names its count, every identifier and the type of change that can close it. The command changes nothing and prints no source text. A source of gaps that it cannot read is a group of the kind `unreadable`.

`tools/improvement-loop/iteration_file.py` adds at most 5 failing competency questions of the last measure to the input and to the target of an iteration.

`uv run python -B kb/gaps.py --project DIR [--kb ALIAS]` gives the same list for the knowledge bases of the project `DIR` (section "Loop in the project of a user").

## Loop in the project of a user

The installed package holds the programs of the loop. The option `--root DIR` of `kb/improve.py` names the project. It stands before the other words and before a subcommand (`apply`, `round`, `round-check`, `evidence`, `targets`). `DIR` is the root of a Git repository. Without the option, the loop works in the repository of the program.

1. **Read the targets.** `uv run python -B kb/improve.py --root DIR targets` prints the keys `kbs`, `targets` and `left_out`. It makes and changes no file, also beside a database with a write-ahead log. `kbs` holds each SQLite file inside the project with the ontology tables: the files of the project catalogue and the files that the discovery finds. The alias of the catalogue gives the name. `left_out` gives each other name with its reason: another project owns the file, the file is absent, a server holds the collection, the file has no ontology tables, or the project only downloaded it. The command opens no file of another project.
2. **Read the gaps.** `uv run python -B kb/gaps.py --project DIR --kb ALIAS`.
3. **Write the iteration file.** Take `kb`, `db` and `build_out` from the entry of `kbs`. Put the file and the run configuration below `_local/`, and add `_local/` and `tmp/` to `.gitignore`. `tools/improvement-loop/run-config.json` is an example of the run configuration. Set `iteration_tests` to `kb` in a project without the folder `tests`.
4. **Run the iteration.** `uv run python -B kb/improve.py --root DIR --iteration FILE --run-config FILE --out LOOP_DIR`, with `loop_dir` of the entry.

- Each relative path of the iteration file, of the round file and of `--out` starts at `DIR`. The program looks for a relative file of an option in the working folder first, then in `DIR`.
- A stored file holds `~` for the home folder of the user, and a path inside the folder of the program starts at this folder. Each step and each later call of `kb/improve.py` reads these paths in both forms, so the project can stand below the home folder. An agent that reads a brief expands `~`.
- The files `.env` and `.env.local` of `DIR` give `APPLY_CHANGES`. The files of the package have no effect there.
- A project without `kb/checks.json` gets the generic checks of the package. `checks` of step `start` names the file. The folder of the knowledge base needs its own `checks.json`; `{}` is enough.
- Step `report` commits a database only when Git tracks it already.
- The cleanup removes the old files of the loop. A project without `tools/improvement-loop/cleanup.json` keeps its equal files.
- Step `start` sets the tag `iteration/KB-N` in the repository of the project.
- `kb/engine_loop.py --root DIR --targets FILE` reads the project log of `DIR`. The package holds no targets file of the engine, so the call names one.

## Terms

1. **Improvement loop**

   A sequence of iterations. Each iteration improves a knowledge base and the code, skills, scripts, instructions and commands that build the knowledge base.


2. **Iteration**

   One pass of the improvement loop. An iteration processes one input and works toward one target.


3. **Run**

   One execution of the plan of one or more iterations. Agents, scripts and commands do the work of a run.


4. **Step**

   One unit of work inside a run. An agent, a script or a command does the work of a step.


5. **Task**

   The work that one step does. Each task has a difficulty and a size.


6. **Finding**

   One defect that a measure of the iteration reports: a defect row of `kb/ontology.py gate`, a failing competency question, a failing test or an open work entry of a build step. A line of `DIR/findings.jsonl` records each finding (section "Findings").


7. **Proposal**

   A change to the code, the skills, the scripts, the instructions or the commands that an iteration writes and leaves unapplied (section "Changes to code, skills, scripts, instructions and commands").


8. **Iteration file**

   The JSON file that the user writes before a run. It holds the input, the target and the settings of each iteration of the run (section "Iteration file and command").


9. **Run configuration**

   The JSON file of the user that maps each task difficulty level to an agent configuration (section "Task difficulty and task size"). Only the run configuration names a provider or a model. The run configuration lies outside the tracked files. The optional key `iteration_tests` sets the tests of steps `measure` and `measure-after`: `suite` (the default) runs the full test suite, and `kb` runs the tests of the folder `tests/NAME/` of the knowledge base of the iteration (section "Reuse of measures"). `kb/improve.py` refuses each other value with the exit code 2. The optional key `max_suspects` sets the highest count of commits of a reopened finding: a positive integer, or `null` for each commit (default 200).


10. **Target name**

    A text that names one target of a round, for example `software`. The user writes it. Pattern: `^[A-Za-z0-9][A-Za-z0-9._-]*$`. Code gives an iteration without a target name a name of its own (section "Iteration file and command").


11. **Round**

    One pass of the improvement loop through all targets of the round file, with 1 iteration per target (section "Rounds").


12. **Round file**

    The JSON file of the user that holds the set of targets, the seed, the launch number and the count of rounds of the launch (section "Rounds").


13. **Round folder (`RDIR`)**

    The folder of the option `--out` of the commands `round` and `round-check`. It lies under `./tmp/` or `_local/`, and Git ignores it. It holds the records of each round.


14. **Launch**

    One start of the driver of the loop by the user. The key `launch` of the round file numbers it.


15. **Probe set**

    A fixed list of 1 to 5 source identifiers of one knowledge base, with a name. The key `probes` of the round file holds the probe sets. The generalization check of a round builds one small knowledge base per probe set and side (section "Benchmark knowledge base").

## Improvement in place

An iteration starts from the current knowledge base, the current build folder and the current code. No iteration rebuilds a knowledge base from scratch. No iteration deletes a knowledge base to start again.

An iteration runs on the database and the build folder of the build: the key `db` of the iteration file names the database of the key `db` of the build state, and the key `build_out` names the folder of the key `out` of the build state. No code of the loop prepares a copy of a build folder. A copy of a build folder keeps the paths of the original folder in its build state. `kb/improve.py` refuses a build state whose key `db` or key `out` names another database or another folder: step `content-change` fails and runs no `kb/build.py`. Each run of `kb/build.py --out FOLDER` writes `FOLDER` into the key `out`, and the keys `reruns`, `step_checks`, `step_checks_before_rerun` and `records` keep the paths of the original folder. `kb/improve.py` also refuses a build state when one of these 4 keys names another build folder: a value of a key `out`, of an option `--out` or of a prefix `out=`, or a path outside the build folder whose last 2 or more parts name a file of the build folder.

An iteration adds content and improves the existing records. Where the iteration needs a change, the iteration also improves the code, the skills, the scripts, the instructions and the commands.

## Iteration file and command

The command `uv run python -B kb/improve.py --iteration FILE --run-config FILE --out DIR` runs the iterations of the iteration file. The options `--iteration`, `--run-config` and `--out` have no default value. The option `--apply-changes` sets `apply_changes` to `true` for the run (section "Changes to code, skills, scripts, instructions and commands").

`--out DIR` names a folder under `./tmp/` or `_local/` of the repository. Git ignores both folders. `kb/improve.py` refuses a `DIR` that Git does not ignore (`git check-ignore`). Each file of the loop goes into `DIR`. The loop writes no file into the database, into the build folder or into a tracked path, except the changes of step `builder-change`.

The iteration file holds the key `iterations`: a list with 1 to 3 entries. Each entry holds these keys:

- `kb`: the folder of the knowledge base, for example `kb/ontology-engineering`.
- `db`: the database file. The key has no default value.
- `build_out`: the build folder of `kb/build.py` (option `--out`).
- `input`: the input of the iteration (section "Iteration input").
- `target`: the target of the iteration (section "Iteration target").
- `held_out`: optional. The path of a file of competency questions and expected answers that no agent of the run reads (section "Held-out competency questions").
- `generalization`: optional. The source list and the folder of the generalization check (section "Benchmark knowledge base").
- `target_name`: optional. The target name of the iteration. Without the key, code takes the folder name of the knowledge base, `:` and the first 12 characters of the SHA-256 of the canonical JSON of the key `target`.

The optional top-level key `round` makes the iteration an iteration of a round (section "Rounds"). It holds the only key `dir`: the round folder `RDIR`. `RDIR` follows the rules of `DIR`. With the key `round`, the iteration file holds 1 entry, the entry holds the key `target_name`, and the entry holds no key `generalization`. `kb/improve.py` refuses the run with the exit code 2 when `RDIR` holds no open round or when `target_name` is not the target of the first position of the round without a progress line. The refusal text names only the target of the call. After a run with the exit code 0, `kb/improve.py` writes the progress line `done` of the position into `RDIR/round-N/progress.jsonl`. A second call with the options of a finished position returns 0 and writes nothing.

`kb/improve.py` writes each output of iteration N into `DIR/iteration-N/`. Each step writes into `DIR/iteration-N/STEP/`. The line of `DIR/iterations.jsonl`, each file `STEP.json` of step `content-change`, each brief `briefs/K.json` of step `builder-change` and the section identity of the report hold the target name. In a round, the line of `DIR/iterations.jsonl` also holds the round and the position, and the section identity of the report holds the round, the seed, the position and the count of positions.

## Rounds

A round is one pass through all targets of the round file, with 1 iteration per target. The count of iterations of a round is the count of targets: 1 to 9. One call of `kb/improve.py` runs the iteration of one target, with an iteration file of 1 entry.

The user decides the set of targets: the key `targets` of the round file. Code decides the order. The user still writes the input and the target of each iteration file (section "Iteration input").

The round file holds these keys:

- `seed`: an integer. Code takes the order of each round from it.
- `launch`: an integer from 1. A new launch needs a higher value than the launch of each earlier round.
- `rounds`: the fixed count of rounds of the launch, 1 to 3.
- `targets`: a list of 1 to 9 different target names.
- `probes`: optional. A list of probe sets. Each probe set holds `name` (a target name), `kb` (a knowledge base folder with a file `kb.json`) and `sources` (1 to 5 different identifiers of the file `sources.jsonl` of that folder).
- `tolerance`: optional. A number from 0 to 1, default 0. The generalization check of a round passes it to `kb/benchmark.py compare --tolerance`.

`kb/improve.py` refuses each other key and each wrong value with the exit code 2.

The order stays fixed inside a round. For each new round, code takes the next row of a Latin square from the seed. The square is a Williams square of the sorted target names. SHA-256 values of the seed order the labels and the rows of the square, so the order does not depend on the random generator of one interpreter version. Over the rounds of one block, each target takes each position 1 time. With an even count of targets, each target stands right before each other target 1 time per block. With an odd count of targets, 2 blocks (the square and its mirror) give this balance. Code tries at most 20 row orders per block and takes the first row order in which no round starts with the last target of the round before. When no row order passes, code takes the first row order and records `boundary_rule` `false`. With 2 targets, this rule cannot hold. A new round takes the next row of the block when the seed and the sorted targets equal the values of the round before. A full block starts the next block at row 0. A changed seed or a changed set of targets starts the next even block at row 0.

The command `uv run python -B kb/improve.py round --round-file FILE --run-config FILE --out RDIR` gives the next iteration. The command prints the maximum agent count of the launch: the count of rounds of the launch times the count of targets times the sum of the values of `agents_per_step` times the round count of a step (3). Then the command prints one JSON line with the key `next`:

- `iteration`, with `round`, `position`, `of`, `target` and `seed`: the first position of the round without a progress line.
- `round-check`, with `round`: each position of the round has a progress line, and the key `check` of the round is `null`.
- `launch-complete`: the count of rounds of the launch reached the key `rounds`. The command starts no other round in this launch.

The command `uv run python -B kb/improve.py round-check --round-file FILE --out RDIR` ends a round: it runs the generalization check of the round and sets the keys `check` and `end` (section "Benchmark knowledge base"). The command starts a new round only when the round before has a value in the key `check`. The option `--skip TEXT` writes the progress line `skipped` with the reason `TEXT` for the current position. The option `--close TEXT` sets the key `check` to `{"status": "not run", "reason": TEXT}` and sets the key `end`, when each position has a progress line. `--close` also writes the report of the round.

The option `--skip` changes nothing in `DIR/state.json`. A skipped position can leave an unfinished run in its output folder `DIR`, for example a step that waits for the files of its agents (exit code 3). The command refuses each other iteration file in that `DIR` (exit code 2). The user therefore runs the next iteration of the round in another output folder `DIR`. A call with the options of the unfinished run continues that run.

An iteration of a round never takes a complete run of an earlier round. When `DIR/state.json` holds a complete run with the same options, the command starts a new iteration after the last iteration of that run. The progress line `done` of the round then names the new iteration.

No agent and no brief names an earlier or a later target. The order lies only in `RDIR/round-N/round.json`, in `RDIR/rounds.jsonl` and in the report of the round. The command `round` prints only the next target. A refusal names only the target of the call. The files that `kb/improve.py` writes for agents (`STEP.json`, `briefs/K.json`) hold only the input, the target and the target name of their own iteration. The report of an iteration records the round, the seed and the position, and no order.

Records of a round:

- `RDIR/rounds.jsonl`: one line per round.
- `RDIR/round-N/round.json`: the round, the launch, the seed, the block, the row, the sorted targets, the order, `boundary_rule`, the commit of `HEAD` at the start, the content fingerprint at the start (`fingerprint`), the start, the end, the check and the stored result of the full test suite of the start (`start_tests`, section "Reuse of measures").
- `RDIR/round-N/progress.jsonl`: one line per finished position: the position, the target, the status (`done` or `skipped`), the knowledge base, the folder `DIR`, the iteration, the path of the report of the iteration, the reason and the time.
- `RDIR/round-N/report.json` and `report.md`: the round, the launch, the seed, the block, the row, `boundary_rule`, the order, the commits at the start and at the end, the check and, per position, the target, the status, the knowledge base, the folder, the iteration, the path of its report and the measures, finding counts and proposals of its `report.json`.

## Steps of an iteration

Each iteration runs these steps in this order. A failure of one step stops no other step. The step writes the failure into `DIR/iteration-N/to-review.md` at the moment of the failure. Each step that needs the output of a failed step records the status `not done`.

1. **`start`**

   Code reads the iteration file and the run configuration. Code checks that each task kind of the run has an entry in the run configuration. Code copies `kb/checks.json` and the `checks.json` of the knowledge base folder into `DIR/iteration-N/start/`. These copies freeze the checks of the iteration. Code creates the Git tag `iteration/KB-N` on `HEAD` and writes a line of `DIR/iterations.jsonl`.


2. **`measure`**

   Code runs `kb/ontology.py gate` with the frozen checks and the output folder `DIR/iteration-N/measure/`, the competency queries of the knowledge base and the tests. Code writes `DIR/iteration-N/measure/measures.json`. A measure that fails gets the value `unavailable`, never 0.

   The key `iteration_tests` of the run configuration sets the scope of the tests. With `suite`, code runs `python -B -m unittest discover -s tests`. With `kb`, code runs `python -B -m unittest discover -s tests/NAME -t tests` for the folder name `NAME` of the knowledge base. Without the folder `tests/NAME/`, code runs no test, and the measure of the tests holds `ran` 0 and a note. The key `tests.scope` of `measures.json` holds `suite` or `kb`.

   The measure of the tests holds the counts `ran`, `failures`, `errors`, `skipped`, `expected_failures` and `unexpected_successes`. The key `outcomes` holds the outcome of each test identifier: `passed`, `skipped`, `expected_failure`, `unexpected_success`, `failure` or `error`. An unexpected success is a defect of the check `tests.unexpected_success`. A test process without the outcome line gives `outcomes` `null`, and code reads the counts from the last line of its output.

   Code takes a stored result of the tests or of the gate when the store holds a result with the same key (section "Reuse of measures"). The key `reused` of `measures.json` holds the path of the stored file for `tests` and for `gate`, or `null`. The key `seconds` holds the seconds of this step for `gate`, `held_out` and `tests`. The outputs of the step hold both keys.


3. **`findings`**

   Code writes a line of `DIR/findings.jsonl` for each defect of the measures inside the target. Code updates the line of a finding that an earlier iteration recorded and adds the target name of the iteration to its key `targets`. A closed line of the knowledge base that the measures report again gets the status `reopened`, inside and outside the target: the key `reopened_by` names the iteration, the step `findings` and the target name, and `reopen_count` grows by 1. The key `reopened_other_target` of `DIR/iteration-N/findings/findings.json` lists each reopened line outside the target with its targets, the iteration that closed it and its suspects. The suspects are the newest 200 commits (hash and subject) of `git log C..S`. The key `max_suspects` of the run configuration gives another count, or `null` for each commit. The key `suspects_total` holds the count of the range, and `suspects_rest` holds the command that prints each commit when the list holds fewer. In the range, C is the commit of the iteration that closed the line (`DIR/iterations.jsonl`), and S is the commit of step `start`. An absent commit gives an empty list and `suspects_total` `null`.


4. **`select`**

   Code selects the findings of the target with the status `not fixed` or `reopened` that the input reaches: the failing competency questions first, then the other findings in the order of the count of affected records. The run configuration gives the count of findings per iteration (`findings_per_iteration`). Code writes `DIR/iteration-N/select/selection.json`.


5. **`builder-change`**

   For each selected finding with a cause in the code, the skills, the scripts, the instructions or the commands, one writer agent writes a change, one reviewer agent reviews it, and one fixer agent fixes the review findings. Code runs the tests of the changed module and the test of the finding. The tests pass when the exit code is 0, 1 test or more has the outcome `passed`, and the test of the finding has the outcome `passed`. When a test that neither the finding nor the change names fails, code runs it again without the patch. A failure there too gives a row in `warnings` of the result and an entry in `to-review.md`, and the change goes on. The key `test_result` holds the outcomes, the counts `passed_count` and `skipped`, and the cause of a test result that does not pass. With `apply_changes` `false`, code writes a proposal. With `apply_changes` `true`, code applies the change and commits it. Builder changes come before content changes, so the content steps use the changed builder.

   The line `builder-change.K` of `DIR/iteration-N/tasks.jsonl` names the open agent task of finding K. The key `role` holds `writer`, `reviewer` or `fixer`. The key `finding` holds the check and the item. The key `files` holds the input files of the role. The key `outputs` holds the output paths of the role. Code sets the role from the files of `DIR/iteration-N/builder-change/`: without `changes/K.patch`, the role is `writer` (input `briefs/K.json`, output `changes/K.patch`). With `changes/K.patch` and without `changes/K.review.md`, the role is `reviewer` (output `changes/K.review.md`). With `changes/K.review.md`, the role is `fixer` (outputs `changes/K.patch` and `changes/K.json`). With `changes/K.json`, the key `role` holds `null`. A writer agent that finds no change writes `changes/K.json` with `patch` `null`. While a change file is missing, `kb/improve.py` stops with the exit code 3. Each call writes the line again, and the next call continues from the files that the agents wrote.


6. **`content-change`**

   Code runs `kb/build.py --rerun STEP` from the first build step that the selected findings name, with the existing options of `kb/build.py` only. When the input holds a source id (input kinds `sources` and `pages`) that `BUILD_OUT/manifest.json` lacks, the first build step is `extract`: steps `extract`, `spans` and `load` give the passages of the new source to the agent steps, and `content-change.json` names the source in the key `unbuilt_sources`. Step `extract` keeps the extraction of each source that `manifest.json` already holds. The loop adds no option to `kb/build.py` and writes nothing into the build state or the build folder. The briefs of the agents of the agent steps hold the items of the input inside the target: `kb/improve.py` writes these items into `DIR/iteration-N/content-change/STEP.json`, and the workflow script of the iteration gives each agent this file. A missing record blocks nothing: the build records it as open work.

   `kb/build.py` stops with the status `waiting` at each agent step. Step `content-change` then waits for the output files of the agents of that build step: the marker file `BUILD_OUT/agent-done/STEP.json`, or the output file of each batch of step `decision-review`. `kb/improve.py` stops with the exit code 3, before steps `measure-after`, `close` and `report`. The next call of `kb/improve.py` runs no second `kb/build.py --rerun`. While an output file is missing, the call runs no build and waits again. With each output file present, the call runs `kb/build.py` without `--rerun`, and `kb/build.py` continues from its build state. Step `content-change` ends when the build state holds the status `complete`. A build state with another status keeps the step unfinished: steps `measure-after`, `close` and `report` run only after the status `complete`.

   The untracked file `DIR/iteration-N/content-change/end-wait.json` ends the wait. The workflow script writes it when the build still waits after its fixed runs. `kb/improve.py` reads only the existence of the file. At the next call, `kb/improve.py` runs `kb/build.py` one time when each output file of the waiting build step exists, else no build. Then the step ends with the status `done`. The keys `end_wait`, `open_units` (the missing output files), `build_status` and `next_step` of `content-change.json` and of the outputs of the step record the end of the wait. `DIR/iteration-N/to-review.md` names the open units. The open units stay open work of the build, and steps `measure-after`, `close` and `report` run.

   The workflow script needs no code outside `kb/improve.py` for this wait. The key `stopped_at` of `DIR/state.json` names the step `content-change` and the missing output files (key `waiting`). After each run of `kb/build.py` with the exit code 0, and at each call that waits without a build run, `kb/improve.py` records the tasks of the waiting build step in `DIR/iteration-N/tasks.jsonl`, with the output file of each task in the key `done_file`. The workflow script gives these tasks to the agents and then calls `kb/improve.py` again with the same options. The workflow script runs no `kb/build.py` and replaces no step function.

   One output folder `DIR` serves each call for one knowledge base. The workflow script calls `kb/improve.py` with an iteration file of 1 entry. A call with the options of an unfinished run continues that run. A call with another iteration file after a complete run starts the next iteration number in the same `DIR`: `DIR/findings.jsonl` and `DIR/iterations.jsonl` keep the lines of the earlier runs, and the key `earlier_runs` of `DIR/state.json` lists the earlier runs.


7. **`measure-after`**

   Code runs the measures of step `measure` again, with the same frozen checks, the same scope of the tests and the output folder `DIR/iteration-N/measure-after/`. When the iteration changed no file and no database, the keys of the tests and of the gate equal the keys of step `measure`: code then takes both stored results and runs no gate and no test (section "Reuse of measures"). The keys `reused` and `seconds` of `measures.json` record the reuse and the seconds.


8. **`close`**

   Code sets the status of each finding of the knowledge base from the measures after the change, inside and outside the target. A finding that the measures no longer report gets the status `closed` and the identifier of the iteration. A closed finding that the measures report again gets the status `reopened`, the key `reopened_by` with the step `close`, and `reopen_count` plus 1. The key `reopened` of `DIR/iteration-N/close/close.json` gives each such finding the keys `in_target` (true when the finding lies inside the target of the iteration), `targets` and `closed_by`. The key `reopened_other_target` lists the reopened findings with `in_target` false. The key `against` names the changes of the iteration that these findings count against: `content_change` (true when step `content-change` ran `kb/build.py`) and `commits` (the commits of the changes of `builder-change.json` with the status `applied`; step `measure-after` gives a reverted change the status `proposal`, and its commit counts not). A finding that step `close` opens gets the target name of the iteration in `targets`. Only a measure closes a finding. A statement of an agent, a marker file or a commit closes nothing. A finding of a test closes only when its test has the outcome `passed`. A skipped, removed or renamed test keeps the finding `not fixed`: the key `test_not_passed` of `close.json` and the failed checks of the report name the finding and the outcome (`skipped`, `did not run`, `identifiers not recorded` for a measure without outcomes).


9. **`report`**

   Code writes `DIR/iteration-N/report.md` and `report.json`. Each iteration writes the same sections in the same order: identity (knowledge base, iteration, tag, commit at the end), input and target, measures before and after, findings opened, closed and reopened, changes and proposals, failed checks, missing inputs, tasks with their task difficulty levels, task sizes and actual sizes, cost (agent calls, seconds, and for steps `measure` and `measure-after` the keys `seconds` and `reused`). The section of the findings lists the key `reopened_other_target`: the findings of another target that step `findings` reopened, with their suspects, and the findings of another target that step `close` reopened, with the key `against`. The section of the changes and proposals holds the count `reopened_against`: the findings of another target that step `close` reopened. Code commits the database file. The database holds only the records of the build.

## Reuse of measures

The content fingerprint is the SHA-256 of the sorted lines "path, file mode, blob hash" of each tracked file and of each untracked file that Git does not ignore, with the content of the working tree. Code reads `git ls-files -s` and `git status --porcelain -z --untracked-files=all`, runs `git hash-object` for each changed or untracked file and leaves out a removed file. A commit of an unchanged content keeps the fingerprint. A commit of a removal also keeps the fingerprint. A change of a file that Git ignores keeps the fingerprint. Without Git, no fingerprint exists.

Code stores each result of the tests and of the gate with a key of its inputs:

- Key of the tests: the SHA-256 of the content fingerprint without the database files (suffix `.sqlite3`) and of the scope of the tests (`suite`, or `kb` with the folder name of the knowledge base), of the Python version and of the platform. The stored file is `tests-KEY.json`. A change of a database therefore keeps the key, and a change of a code, test, skill or instruction file changes it.
- Tests of the loop: steps `measure` and `measure-after` and the start of a round leave out the test files `test_competency_queries.py` and `test_oops_pitfalls.py` (`DATABASE_TESTS` of `kb/improve.py`). Their results depend on the content of a database. The gate measures the same competency queries and the same OOPS pitfalls.
- Key of the gate: the SHA-256 of the content fingerprint without the database files (suffix `.sqlite3`), of the SHA-256 of the database file, of both frozen checks files, of `BUILD_OUT/build-state.json`, of the map index and of the files `cq_file` and `cq_expect` of the build state. A missing file gives the text `absent`. The stored file is `gate-KEY.json`.

The store is `RDIR/measure-cache/` for an iteration of a round (key `round` of the iteration file), else `DIR/measure-cache/`. An equal key means equal inputs. With a stored file for the key, code takes the stored result and runs nothing. A stored result of the tests gets the key `reused_from`. A stored result of the gate holds the paths of the first folder, and code takes it only while that folder still holds `gate.json`. Else code runs the measure and writes the stored file. A gate result with a check of the status `ERROR` gets no stored file. Code reuses a result of the tests only with 0 failures, 0 errors and 0 unexpected successes: a failure can have a cause outside the key, for example a full disk, so the next measure runs the tests again. A run of the tests without the line "Ran N tests" writes no stored file. Without a fingerprint, code runs each measure and stores nothing.

The gate and the held-out questions run in a new process that loads the present code of the repository. A measure after a change of `kb/ontology.py` therefore shows the changed code. Code computes the key again after the run. When a file of the working tree changed during the run, code stores no copy of the result, and the key `not_stored` of `measures.json`, the report and `to-review.md` name the measure and the cause.

Step `measure` of an iteration takes the results of step `measure-after` of the iteration before when the iteration before committed its database and changed nothing else. Step `measure-after` of an iteration without a change takes the results of step `measure`. The suite and the gate then run 1 time per iteration and not 2 times.

With the key `iteration_tests` `kb`, steps `measure` and `measure-after` run only the tests of the knowledge base. General test files can read a database file of a knowledge base, so the full suite still runs 1 time per round: when the command `round` starts a new round, it writes the content fingerprint into `RDIR/round-N/round.json` (key `fingerprint`). When the store holds no reusable result of the full suite for this fingerprint, the command runs the full suite 1 time, writes its output into `RDIR/round-N/start-tests.txt` and stores the result. The command writes the test record of the round start into `RDIR/round-N/start-tests.json` (key `start_tests` of `round.json`). The cleanup of an iteration removes no file of a round folder, so the record stays for the check of the round. With the key `iteration_tests` `suite`, step `measure` of the first iteration of the round takes this stored result.

## Processes

Code runs the tests, the gate, the build and the benchmark as child processes. While a child process runs, the file `running.json` in `DIR` (in `RDIR` for the commands `round` and `round-check`) holds its command, process ID, start time, step and output file. Code removes the file at the end of the process. The output goes to its file during the run.

A call that finds a `running.json` of an earlier call prints the record. When the process no longer lives, the record moves to `running-interrupted.json`.

The optional key `time_limits` of the run configuration holds a time limit in seconds for `suite`, `trial`, `build` or `benchmark`. A process without a value has no limit. At the limit, code stops the process and its child processes and keeps the output. The measure or the step gets no result, and `to-review.md` names the limit, the output file and the command. The command `round-check` reads the key from the file of its option `--run-config`.

## Iteration input

The input of an iteration is the set of material that the iteration processes. The user decides the input before the run starts. No agent, no script and no command chooses the input.

In a round, the user decides the set of targets and code decides the order (section "Rounds"). The user writes the input and the target of the iteration file of each target. Code refuses an iteration of a round whose target name is not the next target of the order.

The key `input` of the iteration file holds a list. Each entry holds the key `kind` and the keys of its kind:

- `sources`: `ids`, a list of source identifiers of the `sources.jsonl` of the knowledge base folder.
- `pages`: `id`, a source identifier, and `pages`, a list of page numbers or of ranges `[first, last]`.
- `terms`: `forms`, a list of written forms.
- `open_work`: `checks`, a list of check names (for example `closure.decision_without_review`), and the optional `items`, a list of item keys.
- `questions`: `ids`, a list of competency question identifiers.

An empty list of entries is an error. Code refuses an identifier that the knowledge base folder does not hold and writes the refusal into the report.

## Iteration target

The target of an iteration is the part of the knowledge base, the code, the skills, the scripts, the instructions or the commands that the iteration improves. The user decides the target.

A `kb_domain` row is one option for a target. A `kb_domain` row records a field of use of a meaning (table `kb_domain` of `kb/ontology.sql`). The user can also choose a target that names no domain.

The key `target` of the iteration file holds a list. Each entry holds the key `kind` and the keys of its kind:

- `domain`: `domain_id`, a row of `kb_domain`.
- `checks`: `names`, a list of gate checks in the form `SECTION.NAME`.
- `questions`: `ids`, a list of competency question identifiers.
- `files`: `paths`, a list of tracked paths of code, skills, scripts, instructions or commands.

Steps `findings` and `select` keep only the defects inside the target. Step `builder-change` changes only the files of a target of kind `files`; without such a target, step `builder-change` writes proposals only. Step `content-change` gives the agents only the items inside the target.

## Findings

The file `DIR/findings.jsonl` holds the findings, one JSON object per line and per finding: the finding key (the check name and the item key), the knowledge base, the cause (`content`, `builder`, `unclassified` or `imported`), the count of affected records, the first iteration, the last iteration, the status (`not fixed`, `closed`, `reopened`) and the iteration that closed the finding (`closed_by`). A file of an earlier version holds the status `open` for `not fixed`, and each command reads both words.

Cause `imported`: a finding of the cause `content` on an imported entity. An imported entity is the subject of asserted facts that all cite a passage of a structured source (extraction record `cut --format rdf`), and its entity has no meaning that cites another passage. Example: a LexInfo property without a domain and a range. No agent of the build fixes the content of a structured source. Steps `select` and `content-change` skip these findings, and the report counts them in the key `imported_not_fixed` of its section findings.

Each line also holds these keys:

- `targets`: the sorted target names of the iterations that hold the finding inside their target. Steps `findings` and `close` write the target name of the iteration.
- `reopened_by`: `null`, or the last reopening of the finding: an object with `iteration`, `step` (`findings` or `close`) and `target_name`.
- `reopen_count`: the count of reopenings of the finding.

Code reads a line without these keys as `targets` `[]`, `reopened_by` `null` and `reopen_count` 0.

Step `builder-change` adds the key `cause_text` to the line of a finding: the text of the key `cause` of the change file of the finding. Code writes the text for the reader. Code compares no free text.

The file `DIR/iterations.jsonl` holds one JSON object per line and per iteration: the identifier, the knowledge base, the tag, the start time, the end time, the input and the target as JSON text, the target name, and the round and the position of an iteration of a round (`null` outside a round).

## Benchmark knowledge base

A benchmark knowledge base is a knowledge base that `kb/benchmark.py` builds from the target files of a benchmark profile (key `targets` of `kb/benchmark.py`) and measures. A measure is a check of `kb/benchmark.py` that gives a value for one property of a built knowledge base. `M4` counts the items with a pitfall. `M5` compares the words of two definitions, not their meaning, and leaves out a component without a gold statement.

A run builds and measures the benchmark knowledge base only when the user gives the instruction.

### Generalization check of a round

The generalization check shows the effect of a change outside the target of an iteration. The command `uv run python -B kb/improve.py round-check --round-file FILE --out RDIR` runs the check 1 time per round, after the last iteration of the round. The check covers all generic changes of the round: the commits from the commit of the round start to `HEAD` that change a file of scope `generic` (section "Changes to code, skills, scripts, instructions and commands"). The command skips its own revert commits and the commits that they revert. A commit that changes only the folders of one knowledge base is no generic change, and the check never reverts it.

The command reverts only changes of the loop. A change of the loop is a commit that a record names with the status `applied`: `changes/K.result.json` of step `builder-change` or `P-K.apply.json` of the command `apply`, in the folder `DIR` of a progress line or in a folder `RDIR/round-*/proposals/`. The key `foreign_changes` of `generalization.json`, the report of the round and `to-review.md` name each other generic commit. When a check fails and no change of the loop stands before its revert step, the round ends with the status `failed`: another check has the same input, and `to-review.md` states that a commit of another writer can be the cause. A round with commits of other writers only gets 1 check.

A probe set is a fixed list of 1 to 5 sources of one knowledge base (key `probes` of the round file). The user chooses the sources. The check builds one small knowledge base per probe set and side, in the folder `G` = `RDIR/round-N/generalization/`.

A check has 2 sides:

- `before`: the commit of the round start. Only check 1 makes this side. A later check of the round takes the side `before` of check 1.
- `after`: `HEAD` at the start of the check.

For each side, code computes `code_fingerprint`: the SHA-256 of the lines of `git ls-tree -r COMMIT` without the files `.sqlite3`. A side takes the folders of an earlier side of this round or of an earlier round with the same `code_fingerprint`, the same SHA-256 of the key `probes` and each build `complete`. The key `reused_from` names the file `builds.json` of that side. The side `after` of a passed check of round N then serves as the side `before` of round N+1, when no code changed in between.

For a side without reuse, code writes the tracked files of the commit, without the databases `kb/**/*.sqlite3`, to `G/check-K/trees/SIDE` and prepares the folder `G/check-K/SIDE/NAME/kb/` for each probe set: the tracked files of the knowledge base folder of the copy without `.sqlite3` files, `kb.json` without the key `extractions`, and `sources.jsonl` with only the entries of the probe set, each with the absolute path of its source file and `extraction` `null`. The build command of a probe build runs from the repository root: the Python of the process, `-B`, `TREE/kb/build.py`, `--db G/check-K/SIDE/NAME/kb/kb.sqlite3`, `--source-list` of the prepared file, `--out G/check-K/SIDE/NAME/build`, `--extractions G/check-K/SIDE/NAME/extractions` and `--max-ocr-agents 1`. The option `--extractions` keeps the copies of the Docling extractions in the probe folder. The command runs each build command 1 time and writes `G/check-K/builds.json`. The probe builds run the agent steps of `kb/build.py`, as each other build: a change of a prompt file shows its effect only in a build with agents. While a build state has another status than `complete` and `G/check-K/end-wait.json` does not exist, the command stops with the exit code 3 and names the waiting builds. The driver gives the agent steps to agents, runs each build again and calls the command again. The file `end-wait.json` ends the wait: a probe set without 2 complete builds then gets the status `unavailable`.

Code measures each complete probe build with the `kb/benchmark.py` of the commit of the round start (a copy in `G/scorer`, key `scorer`), so both sides get the same measure code, and a change of the round does not judge itself. Without this file in the commit, code takes the `kb/benchmark.py` of the running code. The keys `scorer_changed` and `scorer_files` of a check and `to-review.md` name a change of the measure code in the round. The command is `kb/benchmark.py run` with a profile file (name, targets, domain, database, `agents` `false`, and the key `maps` when the map index of the build folder exists), `--no-agents` and `--out G/check-K/SIDE/NAME/benchmark`. Then code runs `kb/benchmark.py compare --tolerance X` for each probe set. The test comparison reads the test record of the round start (key `start_tests` of `round.json`) and the full suite on the working tree of the check. A round of an earlier version without this record takes the stored result of the key `fingerprint`.

Pass rule:

- A measure of `M1` to `M5` of one probe set or a count of failed tests or test errors moves in its bad direction: the check fails.
- A test without a failing outcome before and with one after (list `newly_failed`) fails the check, also when the counts stay equal.
- A test that passed before and that the suite after skipped or did not run (list `no_longer_passed`) gives no result. The list names each test and its outcome.
- A test record without outcomes gives the mark `identifiers` `not recorded`: code compares the counts only.
- A measure without value on both sides (move `absent`) or without entry on both sides (move `not measured`) blocks nothing.
- A measure with a value on one side only gives the probe set the status `unavailable`.
- Another profile, seed, target content or measure code (digest) on the two sides gives the move `not comparable` and the status `unavailable`.
- A ratio measure (`M2`, `M3`, `M5`) whose count of measured records falls by more than the tolerance (list `smaller_base`) gives the status `unavailable`. The command `kb/benchmark.py compare --accept-smaller-base` accepts the smaller count.
- The entry `M4.consistent` compares the consistency of the exported ontology. A move from true to false fails the check.
- The key `tolerance` of the round file (0 to 1, default 0) gives the share of the absolute value before that a move in the bad direction can reach and still count as `same`. 2 builds with agents of the same code give different records. The user sets the value; code holds no hidden limit.

Statuses of a check: `failed` with a move `worse` in one probe set or in the test comparison; else `passed` when each probe set passed and the test comparison has a result; else `unavailable`. A check with the status `unavailable` reverts nothing. The key `without_result` and one entry in `RDIR/round-N/to-review.md` name each probe set and each test side without a result, with its cause. A failed check writes the same entry.

A round holds at most 3 checks. On a failed check below check 3, code reverts the newest generic change that still stands and runs the check again with a new side `after`, also when no generic change stands after the revert. On a failed check 3, code reverts each remaining generic change, newest first, and runs no other check. Code reverts one change at a time: the reverse diff of its commit, and a commit with an explicit path list and the message `revert(SCOPE): restore prior COMPONENT`. Each reverted change becomes a proposal `RDIR/round-N/proposals/P-K.json` with `P-K.patch`: the diff of the commit, the subject as the reason, the test modules of its files, the scope keys, and from the record of the change the finding, the finding keys, the tests, the cause, the evidence, the target name, the iteration and the findings files (key `findings_files`). The command `apply` reads these findings files and names an absent one. A revert that fails goes into `to-review.md`, and code goes on with the next change. The key `reverts_done` of a check records the end of its revert step. A new call after a stop of the process first runs the open revert step of the last failed check, ends the command after a check with the status `passed` or `unavailable`, and prepares no check above check 3.

Statuses of the round check: `no generic change` (no build), `passed`, `failed` or `unavailable` (no key `probes`, or no compared probe set). At the end, the command removes the folders `trees`, writes `G/generalization.json` (the status, the checks with their sides, fingerprints, probe results and test counts, the generic changes, the reverted changes and the proposals), sets the keys `check` and `end` of the round and writes the report of the round with a section for the check. A call after the end prints the stored result.

An iteration of a round takes no key `generalization`.

### Generalization check of one iteration

A run outside a round can start the generalization check of one iteration: the key `generalization` of the iteration file. This check builds a knowledge base with the changed code and scripts: the code steps of `kb/build.py` only. The check measures no change of a skill, an instruction or a prompt file, until the owner decides the entry "loop-L1, writer of G5: side builds of the generalization check stop before the agent steps" of `to-review.md`. The file `generalization.json` lists the measures without a value or without an entry in both runs in the key `not_measured`.

The key `generalization` holds `targets`, the source files of the check, and `out`, its folder under `DIR`. The user chooses the source files. The command of the check is `uv run python -B kb/benchmark.py run --targets FILE... --out OUT/after --db OUT/after/kb.sqlite3 --no-agents`. The same command on the tag of step `start` writes `OUT/before`. The option `--no-agents` keeps the measures that code computes: the check starts no agent. The file `OUT/SIDE/kb.sqlite3` does not exist before the command, and its path lies below the folder of `--out`: `kb/benchmark.py run` builds it from the source files with the code steps of `kb/build.py` of the same tree, in the folder `OUT/SIDE/build`. This build stops before the first agent step. `kb/benchmark.py run` builds no database at a path outside the folder of `--out`. Code moves an earlier folder `OUT/SIDE` aside before the command. Then the `kb/benchmark.py` of the tag scores both databases into `OUT/SIDE/score`. The keys `scorer`, `scorer_changed` and `scorer_files` of `generalization.json` name this code and its change in the iteration. The command `kb/benchmark.py compare OUT/before/score OUT/after/score` lists each measure with its value before and after. The pass rule of the round check applies, with the tolerance 0. A failed check turns each applied change of the iteration into a proposal: code reverts its commit and writes the proposal.

## Git

When Git is available, each agent of a run that changes a tracked file makes at least 1 commit. An agent that changes no tracked file makes no commit. When Git is not available, no agent makes a commit.

Agents of one step that run at the same time write disjoint files (section "Concurrent writes"). Each agent stages only the paths that it wrote, by an explicit path list. No agent stages a path under `tmp/` or `_local/`. Commits run one after another: `kb/improve.py` holds one commit lock in its process, and an agent asks it to commit. The commit message has the form `TYPE(SCOPE): CHANGE` and names the component of the files, for example `fix(tests): repair demo tests` ([generated commit messages](../docs/local-generated-commits.md)). The change file holds the reason, and the result file beside it holds the commit. Both stand in the folder of the iteration. Step `report` commits the database file when Git tracks it. A database that Git does not track gives `not committed` with the cause: only the user decides which databases enter the repository.

## Gaps, unknowns and faults

A gap is a missing part of a record. A known unknown is a missing part that a mark of the knowledge base names. A fault is an error in a record, in the code, in a skill, in a script, in an instruction or in a command.

An iteration closes a gap, a known unknown or a fault only with sources that the knowledge base holds acquired, loaded and indexed at the end of the same iteration. A source that the iteration finds goes through `kb/acquire.py`, the load and the index in the same iteration before it closes an item. An iteration closes an item when these sources give the missing part or the correction. The iteration leaves the other items open for a later iteration.

Code checks this rule in step `close`: each record that closes an item cites a passage of `src_source_passage` whose edition has a row of `src_extraction_record`. Code leaves an item `not fixed` when its record cites no such passage, and writes the item into the report. A record that closes an item is a record of the item that the iteration added or changed: its row, or the extraction record of the edition of a passage that it cites, differs from the state at the start of the iteration. For an extraction record, code compares only the column `text_sha256`: the step `verify-extraction` of `kb/build.py` writes `extracted_on`, `verified_on`, `tool_version` and `span_count` again on each run. Code counts an extraction record as a change only when the edition had no extraction record at the start or when its `text_sha256` changed. Code leaves an item `not fixed` when the iteration added or changed no record of the item, and writes the item into the report.

These rules apply to every gap, every unknown and every fault. An iteration can target them by `kb_domain`.

When the target of an iteration is to fix gaps, the iteration receives the research and the sources about these gaps.

An unknown unknown is a missing part that no mark of the knowledge base names. The knowledge base follows the open world assumption: a fact that the knowledge base does not hold is unknown, and the knowledge base does not state it as false. Measures find unknown unknowns.

## Concurrent writes

The plan of a run prevents 2 writes to the same file or to the same database at the same time. The plan gives each file and each database to one step at a time.

SQLite controls the writes to a database file. A loop folder has two locks. `tools/improvement-loop/loop_call.py` holds `DIR/call.lock` while it searches for a live call and starts one. A second caller waits for the lock, finds the live call and attaches to it. On a host where `ps` gives no answer, a live process number counts as the process of the call, and the tool prints that no start time confirms it. Each call of `kb/improve.py` that writes a loop folder or a round folder holds `improve.lock` of this folder until its end: an iteration, `round` and `round-check`. A second call on the same folder ends with the exit code 2, names the folder and changes no other file. The system ends the lock with its process, so a stopped call needs no repair. `kb/improve.py` runs the loads of the agents of one step one after another.

## Changes to code, skills, scripts, instructions and commands

By default, an iteration proposes each change to the code, the skills, the scripts, the instructions and the commands. The setting `apply_changes` lets the iteration apply the change. Its values are `false` and `true`. The order of the sources of the value: the option `--apply-changes` of `kb/improve.py`, then the key `APPLY_CHANGES` of `.env` (`kb/settings.py`), then the default value `false`.

A proposal is the file `DIR/iteration-N/proposals/P-K.json` with the patch `P-K.patch` beside it. The JSON file holds `proposal_id`, `finding` (the finding keys), `files`, `patch` (the path of the unified diff), `tests` (the test identifiers that the change adds or changes), `test_result`, `reason` and `evidence` (the files and keys that support the reason). Code writes the keys `scope` (`generic` or `kb`), `kb` (the folder name of the knowledge base, or `null`), `target_name`, `finding_keys` (a list of objects with `kb`, `check`, `item` and `cause` of the finding of the brief) and `cause` (the key `cause` of the change file). The report lists each proposal.

The change file of the agents holds the key `cause`: one sentence with the file and the behavior that cause the finding. The rules of the brief `briefs/K.json` state it.

The scope of a change is `kb` when each file of the change lies in the folders of one knowledge base NAME: the folder of its file `kb.json`, `tests/NAME/`, `src/NAME/` or `sources/NAME/`. The scope is `generic` for each other change: generic code, a prompt file, a generic rule file. Code takes the folders of the files `kb.json` that Git tracks or does not ignore. Code skips a file `kb.json` under `tests/`, `src/` or `sources/`: these folders hold the files of a knowledge base, never its folder. Code derives the scope from the paths of the patch. Code never takes the scope from a key that an agent or a file holds.

Rule for a generic change: a change of generic code, of a prompt file or of a generic rule file needs a finding with the same cause in at least 2 targets (`MIN_GENERIC_TARGETS`), or an issue of the project log with at least 2 occurrences (`MIN_OCCURRENCES`). Code takes 2 findings as findings with the same cause when they hold the same check name (cause `content` or `unclassified`), or the same check name and the same item (cause `builder`, and each issue of the project log). An occurrence is one entry of the log that reports the issue: a test, a decision, a change of a state and a duplicate are none. The key `affected` of a finding of a knowledge base counts records and gives no occurrence. The evidence is the lines of the findings files with the status `not fixed` or `reopened`, and the lines of the finding keys of the change with each status. The targets of the evidence are the union of the key `targets` of these lines. A change of scope `generic` without a finding key or with fewer than 2 targets and fewer than 2 occurrences stays a proposal. The refusal text names the targets and the count of occurrences that code found, and the rule.

A finding of 1 target without 2 occurrences in the project log leads only to a change in the folders of its knowledge base. A change of scope `kb` passes when each finding key names the knowledge base NAME. A finding key of another knowledge base refuses the change.

Step `builder-change` applies these rules when `apply_changes` is `true`. It reads `DIR/findings.jsonl`. Each error text joins the key `kept_as_proposal`, and the change stays a proposal.

The user reads a proposal. The command `uv run python -B kb/improve.py apply --proposal FILE [--findings FILE]...` checks the scope of the change, checks the patch with `git apply --check`, applies it, runs the tests of the key `tests` and commits the change. When a test that neither the finding nor the proposal names fails, the command runs it again without the patch. A failure there too gives a row in `warnings` of the result, and the change goes on. The option `--findings` names the findings file of another output folder, for example the file `findings.jsonl` of another target; the option takes any count. The command also reads `DIR/findings.jsonl` of the folder of the proposal (the third parent folder of `P-K.json`) when the file exists. The command computes the scope from the patch before the trial. The command applies nothing when the scope rule, the check or a test fails: status `refused`, exit code 1. The file `P-K.apply.json` beside the proposal holds `scope`, `kb`, `targets`, `findings` (the findings files) and `evidence` (the lines of the evidence). The command writes the status `applying` before it changes a file. After a stop, the next call finds the commit of the patch, or it removes the partial change and starts again.

A proposal for an issue of the project log (check `log.issue`) needs the key `replay`: `before` and `after` with the outcome of each named test, and `patch_sha256`. The command refuses such a proposal without this key or with the digest of another patch. It then runs the named tests again without and with the change. At least one named test fails without the change, and each one passes with it. A skipped test and a test that did not run prove nothing. The command also refuses a proposal that names two issues of the project log.

The command `uv run python -B kb/improve.py evidence --check NAME [--item JSON] --findings FILE...` prints one JSON line with `targets`, `lines` (the count of lines of the evidence), `occurrences` (of the issue of the project log, else 0), `generic_allowed` (`true` for at least 2 targets or 2 occurrences) and `reason` (`targets`, `occurrences` or `null`). Without `--item`, code compares the check name. With `--item`, code compares the check name and the item. The driver of the loop calls the command before a generic change that no proposal carries.

A change that only adds a table or a column follows the same rule. A change that renames or removes a table, a column or a stored key stays a proposal also with `apply_changes` `true`. Code finds an added statement `ALTER TABLE NAME DROP` or `ALTER TABLE NAME RENAME` with and without the word `COLUMN`, on one line and over several lines, with a schema prefix, with a quoted name and with a comment between two words. Code does not find a statement that a program joins from string parts on several lines.

The tests of a patch run in the sandbox of `kb/loop_sandbox.py`, in the loop and in the command `apply`. Without a usable sandbox, no test runs, and the change stays a proposal with the cause. The option `--no-sandbox` of both commands runs the tests with all rights of the user. The key `isolation` of the test result holds the name of the sandbox program, or `none`.

### Issues of the project log

The [DreamOn observation review](../docs/harness.md#review-a-previous-correction) keeps individual journal observations under their original finding. A remedy claim and a scoped verification receipt have different meanings. Neither grants authority to change the engine.

**DreamOn queue order.** The `analyse` stage considers interrupted effects first, then serious events and risks to safety, correctness, authority, privacy or recovery. It considers owner priority within each group. Occurrence count and finding identifier give the fallback order. DreamOn keeps single events, costly successes and valid exceptions in the review. A valid exception explains why the procedure permits the observed behavior.

The [analysis module](dreamon_analysis.py) compares only records with evidence, the same complete scope and the same measures. Give `avoidable_expenditure` and `intervention_cost` a nonnegative `amount`, `currency` and `basis` such as cost per goal. Each measure requires matching currency and basis across records. The module favors greater avoidable expenditure or `avoidable_delay_seconds`, higher `verified_success_rate` and `repeatability_rate` (fractions from zero to one), more `exposures` and lower intervention cost. These values describe the opportunity for review. They prove no savings. For example, when a longer avoidable delay also requires a more expensive repair, `ranking.comparison` reports `TRADE_OFF` and the queue keeps the fallback order. Supply missing scope or correct an invalid measure before comparing those records again.

**DreamOn proposal selection.** The `propose` stage records `proposal.action`, `action_reason`, alternatives and missing evidence. The investigation supplies the cause checks, alternatives and remedy. One prior proposal with matching cause, evidence and scope prompts `REUSE` for review. Multiple matches require review before a decision. A complete local remedy defaults to `REPAIR`. Set `investigation.remedy.action` to `CONTROLLED_RESEARCH` for an investigation request, `PROCEDURE_PROPOSAL` for a procedure review or `NO_ACTION` to keep current behavior. DreamOn also returns `NO_ACTION` for contradictory evidence, missing prerequisites, an interrupted effect, a valid exception, a transfer or a follow-up that invalidates reuse. Resolve the specific cause before proposing again.

Only a local repair can set `implementation_candidate` to `true`. The runner checks stage permissions, budgets and the implementation grant separately. Proposal selection initiates no research, repair, reuse, activation, sharing or publication.

The program `kb/engine_loop.py` takes an issue of the project log (`skills/verified-improvement/logbook.py`) from the first entry to a tested change of the engine: search, recall, reasoning and inference, harness, skills and documents. It uses the findings file, the proposal and the command `apply` of this section. It opens no database of a knowledge base. Each command prints one JSON object. Exit code 0: done. Exit code 1: refused, with the key `cause`. Exit code 2: wrong input. The option `--root DIR` names the repository of the change. `DIR` of `--out` lies under `tmp/` or `_local/`. The command [`/eng_sk_dreamon area run engine`](../docs/harness.md#improve-an-area-with-dreamon) starts `findings` with these options.

The option `--area` names what the loop improves: `engine`, the default, or `project`. `DIR` keeps this name, and the report and the statistics show it. Each area has its own pointer: `improvement` for `engine` and `improvement-project` for `project`. One `DIR` holds one area.

    uv run python -B kb/engine_loop.py findings --out DIR [--area engine|project] [--log DIR] [--limit N|all]
    uv run python -B kb/engine_loop.py brief --out DIR --item ITEM
    uv run python -B kb/engine_loop.py propose --out DIR --change FILE
    uv run python -B kb/engine_loop.py apply --out DIR --proposal FILE
    uv run python -B kb/engine_loop.py report --out DIR [--limit N|all]
    uv run python -B kb/engine_loop.py end --out DIR

DreamOn uses `findings --if-needed` to avoid starting an iteration without an open issue. An unfinished iteration can still close after the last correction. Direct `findings` retains its explicit start behavior.

### Compile a wave from existing evidence

From the checkout run `uv run --offline --no-sync python -B kb/wave_report.py tmp/wave.json` for Markdown. Add `--json` for structured output. The command reads the engine reports and listed local evidence without starting any operation again. Use this input shape and replace the example values with the recorded goal and result.

```json
{"iterations":[{"iteration":1,"goal":"Check method selection","result":"Three cases passed.","models":[],"evidence":["tmp/check.log","tmp/check.time"]}]}
```

Record timings with GNU time format `elapsed_s=%e cpu_user_s=%U cpu_sys_s=%S max_rss_kib=%M exit=%x` in files ending in `.time`. Include unsuccessful attempts. The wave counts each file once across iterations. The file table describes evidence storage, separate from payload bytes. Check missing evidence before comparing results. Correct invalid timing records from source evidence or remove their reference and disclose the gap. This command never infers tokens or money from bytes.

The report separates elapsed development time, including waits, from changes in later work. It counts only proposals that DreamOn applied. Candidate statistics cover the stored proposal tests. Compare the number of executions with distinct test outcomes. If any record lacks timing, the total stays empty and the report gives the coverage. Read the proposal reason, files, named test, expected gain and restrictions before attributing an improvement. A direct development commit needs its own evidence.

1. `findings` compacts the log and reads each group. A group whose component lies in a target of the key `engine` of `tools/improvement-loop/targets.json` gives one line of `DIR/findings.jsonl` with the check `log.issue`. The target with the longest path takes the component, and a file of a knowledge base belongs to none. The pointer of the area moves after the write, so a stop repeats the read and loses no entry. The reply counts each group without a line: ended before the first read (`ended` counts it with the ended known ones), without a target (`without_target`, with its components), without an occurrence, and written by a knowledge base loop (`skipped_own`). An unreadable entry stays before the pointer, and `damaged` names it.
2. `brief` writes `DIR/iteration-N/briefs/K.json` with the issue, its original entries, the files of its targets and the output paths. The caller starts one agent with the prompt `skills/knowledge-curation/agents/verified-improvement.md` and this brief. The agent writes `changes/K.patch` and `changes/K.json`, and it changes no tracked file. `changes/K.json` can hold two more keys: `expected_gain`, the measure that the change moves with its value before and the expected value, and `against`, one case that speaks against the change. `/eng_sk_dreamon area review` shows both and names an absent one.
3. `propose` runs the named tests on a disposable copy of `HEAD`, first with the test files of the patch only and then with the complete patch. The baseline checks the entire patch before applying only test files. The candidate applies the full patch once in a separate disposable copy. There the named tests run alone first. When one of them does not pass, the trial ends, and the reply gives its error. Else the other tests of the changed files run too. In a trial of DreamOn these other tests do not run, and the last line of the commit says so. Before the tests start, the program deletes the settings files `.env` and `.env.*` of each copy, so the tests use the default values of the code. The files of the project stay unchanged. Both proposal and application run the baseline and candidate tests. The program writes a proposal only for a change with this proof. A change takes one issue, because its tests prove one correction. For two issues with one cause, append an entry with `same_cause_as` to the log: `findings` then joins them into one issue. A refusal holds the same keys as a proposal, with `proposal` `null`.
4. `apply` reads the log again, applies the rule for a generic change, repeats the proof and commits. It appends one entry with the state `fixed` and the references of the commit, the tests and the proposal for each unfinished defect of the issue. A repeated call changes nothing.
5. `report` shows each issue with its state, its occurrences and `returns`: the count of the times that the issue came back after a correction. A commit without its log entry has the state `not confirmed`; the next `apply` writes the entry. The command `report` writes no file.
6. `end` reads the waiting entries, writes `report.json` and `report.md` of the iteration, sets its end in `DIR/iterations.jsonl` and starts the cleanup. The next `findings` starts the next iteration and stores the counts of its start. After a stop of the cleanup, run `kb/loop_cleanup.py run --out DIR`.

The states are `not started`, `running`, `not fixed`, `not confirmed`, `partly fixed`, `fixed` and `obsolete`. An entry of a known issue without a state is a new occurrence, so it also ends the state `fixed`.

## Agents and commands

Agents run the scripts and the commands directly. No agent writes a list of commands for another actor to run.

## Task difficulty and task size

Each task carries a task difficulty level and a task size. Each task also carries its actual size when the run knows the size at runtime.

Task difficulty levels:

- 1: a task that code does with no judgment: a copy, a count, a format change, a commit.
- 2: a simple mechanical task with a fixed rule: a triage by a listed rule, a check against a listed value.
- 3: a complex task: a review of a decision against a source text, a definition, a fact, a competency query, a code change.
- 4: a task above the complex class: a task that a run with task difficulty level 3 did not solve on the same input, a design, a plan.

Task sizes (an item is the unit of input of the task kind: a page, a decision, a passage, a row of a check list, a question, a changed line):

- 1: 1 to 100 items.
- 2: 101 to 250 items.
- 3: more than 250 items.

Code sets the task difficulty level and the task size of each task from runtime facts: the reasons of the decisions of a review batch, the check lists of an agent step, the pages of a window, the files of a code change. A task without a runtime fact gets the initial task difficulty level and the initial task size of its prompt file. Each prompt file of `skills/knowledge-curation/agents/` states both. Code splits a task of task size 3 into tasks of task size 1 when the task kind accepts batches.

The run configuration maps each task difficulty level to an agent configuration (key `difficulty_levels`). The task size selects no agent configuration. It sets the batch count.

Code writes each task into `DIR/iteration-N/tasks.jsonl`: the task identifier, the task kind, the task difficulty level, the task size, the actual size (values with units, for example `{"decisions": 100}`), the agent configuration of the run configuration, the result and the seconds.

### Initial values

The implementation of the task difficulty level and the task size set the values of this section. This specification gives no value of its own. The owner records a decision on these values in the line "Owner decision". The line has one of two forms. The form "Owner decision: none." states that the owner recorded no decision. The form "Owner decision: YYYY-MM-DD: TEXT." gives the date of the owner decision and its text. Until the owner records a decision, each value stays open work. A test of `tests/test_improve.py` compares each value of this section with the code of `kb/improve.py` and with the prompt files.

Owner decision: none.

Values in `kb/improve.py`:

- `LEVEL_2_LISTS`: `triage_rule_unchecked`, `document_without_term_run`, `document_without_recognition`. An item of these check lists gets task difficulty level 2. An item of each other check list gets task difficulty level 3.
- `BUILDER_CHANGE_INITIAL`: initial task difficulty level 3, initial task size 1.

Values in the prompt files of `skills/knowledge-curation/agents/`:

- `benchmark-answer.md`: initial task difficulty level 3, initial task size 1.
- `benchmark-builder.md`: initial task difficulty level 3, initial task size 3.
- `benchmark-question_writer.md`: initial task difficulty level 3, initial task size 1.
- `benchmark-sample_checker.md`: initial task difficulty level 3, initial task size 1.
- `checks.md`: initial task difficulty level 3, initial task size 2.
- `cq-writer.md`: initial task difficulty level 3, initial task size 1.
- `decision-review.md`: initial task difficulty level 3, initial task size 1.
- `facts.md`: initial task difficulty level 3, initial task size 2.
- `language-check.md`: initial task difficulty level 2, initial task size 1.
- `link.md`: initial task difficulty level 3, initial task size 2.
- `maps.md`: initial task difficulty level 3, initial task size 1.
- `meanings.md`: initial task difficulty level 3, initial task size 2.
- `pdf-recovery.md`: initial task difficulty level 3, initial task size 1.
- `pdf.md`: initial task difficulty level 3, initial task size 1.
- `recovery.md`: initial task difficulty level 3, initial task size 2.
- `terms.md`: initial task difficulty level 3, initial task size 3.
- `verified-improvement.md`: initial task difficulty level 3, initial task size 1.

## Retry

No step retries a failed task inside the iteration. A failed task becomes an open finding. A later iteration retries it with a changed input: a smaller batch, a higher task difficulty level or added sources.

## Resume

`kb/improve.py` writes `DIR/state.json` after each step: the iteration, the finished steps and the outputs. A new call with the same options resumes at the first unfinished step. A step resumes from its own records: `kb/build.py` resumes from its build state.

## Held-out competency questions

The key `held_out` of the iteration file names a file of competency questions with expected answers. Each target keeps its own file in the key `held_out` of its iteration entry. The iteration measures only the file of its own target. Steps `measure` and `measure-after` run the questions of the file. The measures and the report keep the held-out counts. Without the key, the measures hold no held-out result.

The file lies in a folder that Git ignores. Code refuses a `held_out` file that Git does not ignore (`git check-ignore`). A repository without Git gets no refusal. A file that Git ignores never reaches a copy of the tracked files or a commit.

No agent of the run reads the file. No finding comes from a held-out block: step `findings` and step `close` read the defect lists of the gate, the tests and the build state, and `held-out.json` is none of them. No file that `kb/improve.py` writes for an agent (`STEP.json`, `briefs/K.json`, `tasks.jsonl`, `findings.json`, `selection.json`) names the file or a block of it.

## Several targets in one database

Several targets can share one database file. The measures after each iteration cover the whole database, not the target only. Steps `findings` and `close` therefore read each line of `DIR/findings.jsonl` of the knowledge base, inside and outside the target.

A closed finding of another target that the measures report again gets the status `reopened`. Step `findings` reopens a finding that came back before the change of the iteration: the finding counts against the commits since the iteration that closed it, and the report lists these commits (key `suspects`). Step `close` reopens a finding that came back after the change of the iteration: the finding counts against the changes of the iteration, and `close.json` and the report list it under `reopened_other_target` with the key `against`.

Code reverts no change for a reopened finding. The user or the manager of the round decides.

## Workflow

The Python entry point `tools/improvement-loop/launch.py` runs one round: one iteration of `kb/improve.py` per target in the Latin square order, followed by the round stop. The owner authorizes each launch with EXECUTE. The helpers in `tools/improvement-loop/` run the fixed commands. The original `tools/improvement-loop/workflow.js` remains the reference for the Workflow-tool interface and phase order. In both, a task of the kind `change` repairs the loop: a task `change` with another scope than `loop` changes no file, and the report names it. Code takes the result of the generalization check from `kb/benchmark.py compare`.

### Python round coordinator

Run these commands from the root of the worktree. Use the project Python environment from `uv sync`. The Python coordinator uses the fixed helpers in this directory and a Work runner that can claim and service requests. The coordinator does not configure a model account. Keep the existing Workflow script as the reference for phase order and limits.

| Action | Command |
|---|---|
| Check the worktree and original build inputs | `uv run --no-sync python -B tools/improvement-loop/launch.py check` |
| Start the first authorized round | `uv run --no-sync python -B tools/improvement-loop/launch.py start --execute --round 1` |
| Inspect its saved state | `uv run --no-sync python -B tools/improvement-loop/launch.py status --round 1` |
| Resume the same round after the runner supplies a result or the operator restores an input | `uv run --no-sync python -B tools/improvement-loop/launch.py resume --round 1` |
| Request a stop before the next operation | `uv run --no-sync python -B tools/improvement-loop/launch.py stop --round 1` |
| Continue a stopped round | `uv run --no-sync python -B tools/improvement-loop/launch.py resume --round 1 --continue-stopped` |

One start covers one round. An operator supplies `--execute` only for an authorized launch. The coordinator records the baseline and seed. The worktree permits one unfinished round. Its fixed helpers use the prepared environment offline and preserve earlier iteration records. The check lists KBs without benchmark probes. It checks the identity of the original build folder and database before the round writes data. A missing optional held-out file leaves its target without that measure. A missing required input returns status `blocked` and exit code 2. Restore the matching input before resuming. Keep the Git branches, original sources, earlier run records and SQLite files in place.

**Runner interface.** A waiting coordinator returns exit code 3 and a JSON object with `request`, `id` and `fingerprint`. The Work runner owns the following cycle. It reads the named request, claims it with `launch.py claim --round 1 --id ID`, and dispatches the task once to a worker with the prescribed role and file permissions. It sends the worker’s result object on standard input to `launch.py submit --round 1 --id ID --fingerprint HASH`, then runs `launch.py resume --round 1`. Use the same interpreter and script path as the table. Continue until a terminal state or a recorded blocker. The owner does not need to operate this cycle. The worker must have a host sandbox suitable for the brief. The host must grant write access only to the assigned outputs or detached candidate. The host must keep the active coordinator, Git metadata, other worktrees and held-out data outside the worker’s write permissions. A JSON claim alone does not constrain the worker’s filesystem access.

**Changes under test.** The coordinator uses a detached candidate for a round-stop repair. It checks the candidate patch and runs the selected tests against disposable files. `kb/loop_sandbox.py` states one sandbox policy. A test process reads the disposable tree, the Python runtime, the project packages and the system programs and libraries. It writes the disposable tree and its own temporary folder. It has no network. It reads no private file of the disposable tree. A trial of DreamOn has no disposable tree: its test process [reads the project and writes its temporary folder only](../docs/dreamon-effects.md#prove-a-patch-in-the-files-of-the-project). A child process stays in the same sandbox. The run stops each child at its end, also a child that starts its own session: Linux ends the process namespace, and macOS stops each process that keeps the profile. macOS identifies these processes by a service name that only the profile of the run allows, so the run also finds them after the loss of the temporary folder. When the launcher itself ends, also after SIGKILL, a guard process on macOS stops these processes and removes the temporary folder and the snapshot of the run. It leaves a trial checkout in place. On Linux, Bubblewrap ends the processes, and the temporary folder stays. The project packages lie in the Python base runtime or in the `.venv` folder of the checkout; that folder can be a link. The launcher gives child interpreters the sandbox package path through `PYTHONPATH`. Linux accepts a Python base under `/usr` or `/opt`. It also accepts the running project environment when its `.venv/bin/python` points to the active CPython executable under the default `~/.local/share/uv/python/` installation. The sandbox mounts only the runtime’s own `bin` and `lib` directories and the project packages read-only. Check the interpreter and those directories if the sandbox refuses the runtime. Never disable isolation to retry. Linux requires Bubblewrap (`/usr/bin/bwrap`) with user and network namespace support. macOS requires `/usr/bin/sandbox-exec`; `git` in the sandbox comes from `/Library/Developer/CommandLineTools`. The benchmark procedure of `tools/improvement-loop/launcher_benchmark.py` runs on Linux only, with a Python base runtime under `/usr` or `/opt`. `launch.py check` prints the state of this runtime under the key `probe_runtime`. When no probe build can run, the coordinator applies no generic proposal: the task gets the status `held` with the cause, and the other tasks go on. A missing isolation capability holds the change. A test ran when its outcome is another one than `skipped`; the key `executed` of the test line counts these tests. A test run counts as clean when at least one test ran and the run holds no failure and no error. A run without an executed test gets the state `no test ran`: it starts no fixer, and the report names the folder of the test identifiers. The coordinator retains the evidence and records the reason. The Python path preserves earlier iteration history and source files.

**Benchmark code.** The benchmark procedure specifies one scorer for both database snapshots. The original script describes a before run from the round-start checkout. When a generic proposal changes the benchmark program, one of its project Python imports or a data file of the measure, the coordinator holds it before application and records the affected paths. The data files are each `.json`, `.sql`, `.toml` and `.lock` file that these modules name, the files `kb/*/checks.json`, `kb/benchmark/*.json` and the prompt files `benchmark-*.md`. Other eligible proposals use the common scorer and two revision-specific builds. The Python launcher retains the original workflow’s agent-enabled scoring through worker requests. The separate `kb/improve.py round-check` command scores completed builds with `agents=false`. The comparison records the scoring route.

**Sandbox checks.** Run `uv run --offline --no-sync python -B -m unittest -v tests.test_loop_test_sandbox`. The tests select the host backend and check child imports, isolation, timeout and cleanup. If Linux rejects the current Python base, the tests verify that refusal and use the system Python as a fixture. A fixture pass covers the sandbox behavior with that interpreter only. If the host lacks the backend, the tests report the missing capability. Provide the required runtime before retrying. Never run proposed code outside the sandbox.

**Coverage of the comparison.** A probe set holds the 2 smallest HTML or Markdown sources of a knowledge base. `tools/improvement-loop/probe_sets.py` counts the source types with a probe and the source types without a probe. The result of each generalization check and the report of the round state both beside `passed`. A probe file of an earlier version gives the text `coverage of the source types not recorded`.

**Fixed agent counts.** When a step has more units than agents, the coordinator starts the fixed count of agents and records one failure entry with the total, the limit and the units without an agent. A decision batch without a reader becomes open work in the build state. A staged source that code cannot register gets a failure entry with its stage and its error.

**Recovery.** Inspect `status` and the current round’s `tmp/improvement-loop/dispatch/round-N-LM/` journal. Commands and claims carry stable IDs. If a process stops during an operation, inspect its saved request, receipts, logs and actual outputs. Recover the original worker’s result for an outstanding claim. An uncertain command result requires reconciliation before another execution. Keep the journal. A stopped round returns exit code 4 on resume until the coordinator receives `--continue-stopped`. A stop allows an operation already in progress to finish.

**Read-only input review.** `launch.py review-inputs --execute` dispatches one read-only review of build-state availability. Use `--input-review` on its claim, submit, status and resume commands. This review has a separate journal and supplies no round authorization.

Arguments of the script and their default values:

- `round`: 1. `launch`: 1. `seed`: 1.
- `root`: `.`, the working folder of the session.
- `work`: `tmp/improvement-loop`, the folder of the temporary outputs.
- `tools`: `tools/improvement-loop`. `targets`: `tools/improvement-loop/targets.json`. Its optional key `engine` holds the targets of `kb/engine_loop.py`; a round reads only the key `targets`.
- `spec`: `kb/IMPROVEMENT-LOOP.md`. `skill`: `skills/knowledge-curation/SKILL.md`.
- `agents`: a map from the agent roles `level-1` (commits), `level-2` (one fixed command), `level-3` (every other task) and `level-4` (the decision of the round stop) to a model of the harness. A role without a value runs on the model of the session. No tracked file names a model.
- `limits`: the fixed limits of the script (calls of `kb/improve.py` per iteration, agents per step, tasks of the round stop, reverts, rounds whose logs stay). Each limit keeps a fixed number.

Settings of the tools (`kb/settings.py`: the key of `.env`, else the default value): `IMPROVEMENT_LOOP_WORK` (default `tmp/improvement-loop`), `IMPROVEMENT_LOOP_RUN_CONFIG` (default `tools/improvement-loop/run-config.json`) and `IMPROVEMENT_LOOP_HELD_OUT` (default `_local/held-out`, the folder of the held-out competency questions). The run configuration `tools/improvement-loop/run-config.json` maps each task difficulty level to the agent role of the same number.

Each command runs from the repository root. Each file that the commands write holds the paths inside the repository relative to the root, and the home folder of the user as `~` (`kb/paths.py`). No stored file names the folder of the machine.

Temporary outputs, all under `tmp/`:

- `tmp/improvement-loop/loops/NAME/`: the loop folder of each knowledge base (`findings.jsonl`, `iterations.jsonl`, `state.json`, the iteration folders).
- `tmp/improvement-loop/rounds/round-N/`: the collection, the decision, the generalization checks and the report of each round.
- `tmp/improvement-loop/probe/`: the probe sets of the generalization check.
- `tmp/improvement-loop/logs/` and `tmp/improvement-loop/test-ids/`: the logs and test lists of each launch. The round stop deletes those of the rounds older than the last 3 (`tools/improvement-loop/clean_rounds.py`).
- `tmp/build-NAME/`: the build folder of each knowledge base.

Files that a run on another computer needs, besides the tracked files:

1. **Python environment.** Run `uv sync` one time in the clone. The tools and `kb/build.py` need the packages of `pyproject.toml`.
2. **Source files.** `uv run python -B tools/improvement-loop/fetch_sources.py` downloads each missing file of `kb/NAME/sources.jsonl` and `kb/NAME/sources-staged.jsonl` that has an http or https `download_url`. Its output lists the entries without such an address (key `without_address`): copy their files from `_local/sources/` of the first computer.
3. **Build folders.** Copy `tmp/build-NAME/` of the first computer. The files of a build folder hold paths relative to the repository root (`kb/paths.py`), so the copy works in the clone without a change.
4. **Held-out competency questions.** Copy `_local/held-out/` of the first computer, or set `IMPROVEMENT_LOOP_HELD_OUT`. No agent reads it.
5. **Finding history.** Copy `tmp/improvement-loop/loops/` of the first computer to keep the findings, the iterations and the proposals. Its files also hold paths relative to the repository root. Without the copy, the loop starts with empty findings.

## Cleanup

Each iteration ends with a cleanup (`kb/loop_cleanup.py`). Step `report` of `kb/improve.py` and the command `end` of `kb/engine_loop.py` start it after they wrote `report.json` and `report.md`. The cleanup does five steps in this order. Each step needs the proof of the step before it. A step without its proof stops the cleanup, and each raw file stays.

1. `compact` compacts the project log. Proof: the pointer `compaction` stands at the last entry. A repository without a project log has the state `not applicable`.
2. `measures` stores the values of the iteration (section "Statistics"). Proof: the program reads the stored rows again.
3. `report` computes the SHA-256 of `report.json` and `report.md`. Proof: both files and both digests. The program compares them again before the first removal.
4. `list` writes `DIR/iteration-N/report/cleanup-list.json`: each file with its size, its class and its reason, and each file that stays with its reason. Proof: the file and its SHA-256.
5. `remove` removes each listed file that did not change after the list, and writes `cleanup.json`.

After a stop, repeat the cleanup with the command `run`. A file of the earlier list that is absent counts as removed by the earlier run. A stop of the cleanup does not fail step `report`: `DIR/iteration-N/to-review.md` and the output `cleanup_reason` hold the cause.

    uv run python -B kb/loop_cleanup.py [--root DIR] list --out DIR [--policy FILE] [--log DIR] [--limit N|all]
    uv run python -B kb/loop_cleanup.py [--root DIR] run --out DIR [--policy FILE] [--log DIR]

`list` shows the files and changes none. `run` works on the highest `iteration-N` of `DIR` that holds `report.json`, so a stopped cleanup has its repeat also after the next `findings`. Exit code 0: done. Exit code 1: stopped or incomplete, with the cause. Exit code 2: wrong input.

`cleanup.json` holds each removed path with `bytes`, `class` and `reason`, the sums of each class (`classes`), the proofs (`steps`), the counts of the files that stay for each reason (`stays`), the folders that the program cannot read (`unread_folders`) and `errors`.

**Classes.**

- `iteration-file`: the temporary files that no later step reads. `kb/improve.py` keeps those of the last 3 iterations (`KEEP_ITERATIONS`). The class holds:
  - in each iteration folder `DIR/iteration-K/` older than the last 3 iterations: each file except `report.json`, `report.md`, `tasks.jsonl`, `proposals/` and `to-review.md`;
  - in the store of measures: each stored result that the last 3 iterations did not write and did not reuse;
  - in the build folder: each record of a replaced build step (suffix `before-rerun-N` in `agent-done/`, `agent-checks/` and `work/decision-review/`) older than the last 3 reruns;
  - in the build folder: each entry of `work/STEP/` (not `work/decision-review/`) older than the start of the oldest kept iteration.
- `commit-copy`: a file of a copy of a commit whose bytes the Git history holds.
- `test-cache`: a file of a cache of tests.
- `temporary-log`: a log that is not newer than the end of the iteration of the stored report.
- `stale-index`: a cache file of a search index, a vector index or a file check whose database the searched folders do not hold. The name of the file is a digest of the path of its database. The program searches the paths of the catalogs, the parent folder of the repository, the temporary folders and `database_roots`. It opens no index and no database.
- `log-segment`: the files that `preview` of `skills/verified-improvement/logbook.py` releases.
- `duplicate`: a file below `tmp/` whose SHA-256 equals the digest of another file below `tmp/` or `_local/`. One file stays: a file below `_local/`, else a named file, else the oldest one. The files of a loop folder and of another Git repository are no duplicates.

**Files that stay.** The reason stands in `stays`.

- A file that a record or a program names. Records are the tracked text files, the text files below `tmp/` and `_local/` with each name ending and without one, the entries of the project log and the messages of the tags. A file with a zero byte in its first 8,192 bytes is no text, except UTF-16 text with its byte order mark. Capital letters make no difference between two paths. A named folder below a direct child of `tmp/` or `_local/` protects its files. A record of the same place protects nothing, and the lists of the cleanup are no records.
- A database that a catalog names. When a catalog is not readable, each SQLite file stays.
- Each file below `tmp/` and `_local/`, when the program cannot read a record or a folder of the repository. Each index, when it cannot read a folder below the parent folder of the repository or below `database_roots`. An unreadable folder of the temporary folders stops nothing, because other programs own such folders: `unread_folders` names it.
- A file of a running workflow: a process holds the file or its place, a command line or a working folder names it, or the place changed in the last `min_age_hours` hours. The program asks `lsof` and `ps`. Without them, only the class `iteration-file` goes. For this class, only a process that holds the file counts.
- A tracked file, a symbolic link, its target, and a path of `never`.
- An index of a closed knowledge base (`closed`), an index above `largest_index_bytes`, and each index and each group of equal files when the repository has no policy file of its own.

The first line of `DIR/iterations.jsonl` gives the start of the loop. An entry of the build folder that is older than this start belongs to a build outside the loop, and it stays. Without this line, each of these entries stays. `cleanup.json` names them under `kept_before_loop` (`count`, `folders`, `cause`).

**Policy.** `tools/improvement-loop/cleanup.json` holds `min_age_hours`, `duplicate_min_bytes`, `largest_index_bytes`, `places` (`path` below `tmp/` and `class`: `commit-copy`, `test-cache` or `temporary-log`), `never`, `not_records` (files that name paths and protect none) and `database_roots`. `*` stays inside one part of a path. The optional file `_local/cleanup.json` of the user adds protection: `never`, `closed` (the first characters of the names of cache files) and `database_roots`.

**Limits.** An index whose database lies outside the searched folders goes, and the next search builds it again: add the folder to `database_roots`. A path that a program joins from several texts names no file. A saved reply of `list` below `tmp/` or `_local/` names each listed file, so these files stay: `not_records` takes such a file. `lsof` can hide the processes of another user. The cleanup reads each text file below `tmp/` and `_local/`, so it needs minutes when these folders hold gigabytes.

No iteration deletes a database of a knowledge base, a source file under `_local/sources/` or a source list. With `IMPROVEMENT_LOOP_PRESERVE_HISTORY=1` the cleanup removes nothing.

## Statistics

`_local/improvement-statistics.sqlite3` holds the values of all iterations. The reports stay the source: `build` writes the file again with equal rows. Git ignores the file.

    uv run python -B kb/loop_statistics.py [--root DIR] build [--loops DIR]... [--file FILE]
    uv run python -B kb/loop_statistics.py [--root DIR] show [--file FILE] [--area A] [--target T] [--measure NAME] [--limit N|all]
    uv run python -B kb/loop_statistics.py [--root DIR] page [--file FILE] [--to DIR]

The key `statistics` of `report.json` gives the iteration rows. For a report without this key, the program takes the values from its other sections.

`build` also reads the DreamOn aggregate from `tmp/architecture-results/dreamon/cumulative.json` when it exists. The same SQLite file stores the aggregate in `dreamon_summary` with its schema version, source path and source SHA-256. The builder reads the report projection and does not open DreamOn's private working database. Run `show` without area, target or measure filters to read the project-wide aggregate under `dreamon.summary`. Ordinary work, improvement overhead and measurement coverage retain the definitions in the [DreamOn reporting guide](../docs/reporting.md#read-dreamon-iteration-and-cumulative-reports). If the next projection is unavailable, the build keeps the last readable aggregate and reports an invalid projection in `unreadable`. Regenerate the projection from the existing DreamOn ledger, then run `build` again.

- `iteration`: identity, area (`knowledge` or `engine`), target, commit, start and end.
- `measure`: name, moment (`before` or `after`), version of the definition, value, unit, number of cases, conditions, source file and its SHA-256. An absent value stays null, and `absent_cause` gives the cause. It never becomes 0.
- `issue`: reference, count before, count after, returns and state. A finding of a knowledge base has no count of occurrences.
- `change`: commit or proposal, cause, test and result.
- `cleanup`: files and bytes of each class.

The measures are `failing_questions.CHECK`, `failing_tests`, `findings_not_fixed`, `level_1_tasks_by_program` (tasks of level 1 that a program did, divided by all tasks), `repeated_issues` (issues with 2 or more occurrences) and `returned_issues`. A count of issues or findings observes one log or one findings file, so its number of cases is 1. `agent_tool_calls`, `answers_used` and `search_seconds` have no source in the loop: their value is null with the cause `not measured`.

The `show` command compares each iteration’s before and after values. It also compares the after value with the latest earlier value for the same loop, area and target. The reader checks definition version, unit, case count and conditions first. It returns `equal` or `changed` with the signed `change` (`difference` retains the same value for older readers). `not comparable` names different or missing fields and `not measured` names the missing observation. Each side gives its source file and digest. `returned` lists issues that recurred after a correction.

Assessment version 2 separates a component change from a goal benefit. For example, a rise from 10.870 to 17.385 ms of CPU time in one sample gives a change of +6.515 ms. This sample gives no latency verdict. The reader preserves the earlier direction label in `historical.direction_only` with version 1. DreamOn status passes through this distinction. The `page` command writes `_local/improvement-statistics/index.html` with changes, assessments, recurrent issues and removal counts. An unreadable input leaves the last stored rows available.

### Compare independently verified goals

Use existing records only. Run the following command on a local JSON file. It prints one JSON object with a Markdown view and never invokes the workload, modifies the input or rebuilds SQLite.

    uv run --offline --no-sync python -B kb/loop_statistics.py compare --file _local/comparison.json

Give the file three objects, `before`, `after` and `policy`. The [test fixtures](../tests/test_goal_comparison.py) give complete examples with synthetic values. The [assessment reader](goal_comparison.py) owns the field names and rules.

- Start each period with `goal_accounting.comparison` from the [workflow reader](../harness/workflow_usage.py). Match all eligible goal identities across periods, including failures. Each source digest must identify a distinct observation. The success fraction counts verified goals over eligible goals. `cost` counts all attributable charges, including failed attempts. `cost_per_success` divides that amount by distinct verified goals. Zero successes give no ratio. Keep the currency, `rate_version` and `basis` explicit. The basis `recorded_dispatch_charge` covers only those charges. Historical benchmark ratios for successful attempts cannot replace this denominator.
- Give both sides the same `context`. Include all [context fields](goal_comparison.py) and the predeclared number `required_k` of independent occasions per case, at least two. Explain any inapplicable condition. Record actual verification evidence for `quality_pass` and `duties_pass`. Give the number of comparable cases in `independent_trials`, their distinct `trial_ids`, the number with correct outcomes on every occasion in `consistent_correct`, and the evidence reference in `repeatability_source`. Supply `traceable_goals` for the whole population. The reader requires matching case populations and equivalent or higher repeatability and traceability. Keep contradictory evidence in `conflicts`.
- Give `policy` version `2`, `predeclared: true`, `source`, `rationale`, `revision` and `metrics`. Each metric names its own `unit`, `source`, `rationale`, `equivalence`, `inclusive` and `material`. Two nonnegative equivalence margins specify the allowed decrease and increase. For example, `[0.2, 0.1]` with `inclusive: true` admits changes from −0.2 through +0.1 in the declared unit. A material difference must clear that interval and reach the stated magnitude. Use currency codes, `s` or `fraction`. Declare applicable hard bounds as `limit` with `side` (`min` or `max`), `value` and `inclusive`. A limit concerns the stated quantity. A mean cannot prove that every request met a deadline.
- Give each side a nonnegative `uncertainty` radius per metric in its own unit. Zero requires evidence. The reader adds the two radii to bound the signed change. It checks each hard limit against the later observation and its own radius. `UNKNOWN` identifies missing evidence and `INCONCLUSIVE` marks a range that cannot settle the decision. A failed or unresolved hard limit prevents promotion. Inspect `reasons`, recover missing facts from the original records and reuse the offline command.
- Read the time comparison only for matching successful goal identities at equivalent total cost and success. A material reduction in both total spend and time reports `joint_reduction`. It supplies no equal-cost claim. Check cost per success separately at equivalent success. A higher success fraction requires equivalent total cost or mean elapsed time over all eligible goals. `success_constraints` names which conditions hold. Never add the joint outcome to an independent count of savings.
- DreamOn calls the same assessment on an ordinary-use `effect_review`. Give the review `comparison_policy` and `measurements` with `baseline` and `later` inputs. Each exposure needs a matching `goal_id`, independent `check_receipt` in its evidence list, `case_id`, distinct `occasion_id`, `required_k` and `independent: true`. The reader derives repeatability from actual checks. It excludes a mismatched population or incomplete evidence from dependent judgments. A missing comparison never prevents review of other evidence.

## Web research

The agents of step `meanings` and the agents of an iteration whose target is gaps search the web for definitions and sources. Each source that they find goes through `kb/acquire.py` before it closes an item (section "Gaps, unknowns and faults").

## Loops

No step runs an unconstrained loop. Each step has a fixed round count of at most 3: one work round, one review and one fix. The plan of a run states the round count of each step. No retry repeats the same input.

A run holds at most 3 iterations: the limit of 3 entries per iteration file stays. An iteration of a round runs alone in its run. A round holds 1 to 9 iterations, and a launch holds a fixed count of 1 to 3 rounds (key `rounds` of the round file). The run configuration states the agent count of each step (`agents_per_step`) and the count of findings per iteration (`findings_per_iteration`). Before a run starts, `kb/improve.py` prints the maximum agent count and the round count of the run.
