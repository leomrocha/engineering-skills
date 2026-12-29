# Benchmark of Engineering Skills

The benchmark runs declared cases with declared variants, measures time, memory and work, scores each result with an independent scorer and keeps each raw observation. The project authors maintain the benchmark and selected the cases. This page describes the commands, the interface of a suite, the interface of a renderer, the metric dictionary and the files of a run.

## Run the benchmark

`eng_sk` is the launcher of the project. In a project with an installed runtime it stands for `python -B .engineering-skills/run.py scripts/eng_sk.py`. In a checkout it stands for `uv run --offline --no-sync python -B scripts/eng_sk.py`. Both forms run the same code.

```sh
eng_sk benchmark
```

The command runs the profile `quick`: a few cases of the public suites, one time each, offline, without an account or a private database. The routing suite also tries the local classifier when it finds spaCy. It checks the prerequisites, runs and scores the attempts, writes the report and prints one table. A row of the table gives the correct answers of the product, the correct answers of the baseline and the time of a suite. Below the table, the command prints each supported claim, the report path and the reproduction command.

| Command | Result |
|---|---|
| `eng_sk benchmark --list` | Suites, cases, sizes, expected demand, prerequisites and exclusions. It starts nothing. |
| `eng_sk benchmark --table [RUN]` | Table of a saved run, or of the latest run. It executes nothing. |
| `eng_sk benchmark --profile quick` | The default. Its values support no claim about performance. |
| `eng_sk benchmark --profile standard` | Every public suite with 5 repetitions, the calibration of the instruments and the statistics of the knowledge bases |
| `eng_sk benchmark --profile full` | The standard cases with scale, stress and local model cases, and 10 repetitions |
| `eng_sk benchmark --suite NAME --case ID --seed N` | One case |
| `eng_sk benchmark --compare RUN_A RUN_B` | Comparison of two saved runs. It executes nothing. |
| `eng_sk benchmark --resume RUN` | Check of the inputs, then the unfinished attempts only |
| `eng_sk benchmark --render RUN` | New pages from the saved evidence |
| `eng_sk benchmark --verify RUN` | Check of schemas, digests, accounting, calculations, links and pages |
| `eng_sk benchmark --levels` | Comparison of a named model alone, with the skills and with the tested feature. It makes model calls. See [Compare a model with and without the skills](#compare-a-model-with-and-without-the-skills). |
| `eng_sk kb-stats` | Statistics of the knowledge bases, see [kb-stats](../docs/kb-stats.md) |

Options of a new run: `--repetitions`, `--warmups`, `--concurrency`, `--retries`, `--budget-seconds`, `--budget-memory-mb`, `--output DIR`, `--extension DIR` (private suite modules), `--role`, `--kb-stats fast|exact|none`, `--json`. Progress goes to standard error. `--json` prints one object on standard output. `eng_sk benchmark --help` gives each default.

| Exit code | Meaning |
|---|---|
| 0 | The work is complete and each criterion holds. |
| 1 | A criterion failed: a wrong result, a crash, a timeout, a regression or a failed verification. A failure of a variant that is only a baseline stays visible and does not set this code. |
| 2 | Wrong usage or unusable input |
| 3 | Required coverage is incomplete, or a suite or renderer has a problem. |
| 130 | The user stopped the work. |

A case is optional when it needs a local model, a live provider or a person, or when only the profile `full` holds it. An absent optional case stays visible and does not set the code 3.

The default output folder is `_local/benchmarks/` of the project. The command writes a `.gitignore` into that folder, so no commit takes a private result. Each run has a new folder.

The case files describe their design, their split and their known bias: [evidence](cases/evidence/README.md), [goals](cases/goals/README.md), [judgment](cases/judgment/README.md), [reasoning](cases/reasoning/README.md), [reports](cases/reports/README.md), [reuse](cases/reuse/README.md), [routing](cases/routing/README.md), [search](cases/search/README.md), [software](cases/software/README.md). [Offline comparisons](cases/external/offline_comparisons.json) fixes the external comparisons.

The tasks of the three levels have their [own description](cases/levels/README.md).

[Existing measures](existing-measures.md) lists the earlier measures of the project and their place in this benchmark.

`uv run --offline --no-sync python -B benchmarks/knowledge_replies.py` shows the replies of the knowledge server outside a benchmark run: a compact search without sources, the general rules beside references, and a change of the package files while the server runs. It uses invented records, and gives exit code 0 when each case is correct. `--source DIRECTORY` runs the same cases on another source tree. [The search reference](../docs/kb-search-backend.md) states the rules.

`uv run --offline --no-sync python -B benchmarks/grammar_reading.py` reads 16 sentences and expressions with versioned languages, and prints the fields, the checks and the problems. It uses invented examples from software, mechanical and electrical engineering. `--source DIRECTORY` selects another source tree, and `--commit COMMIT` the files of a commit.

`uv run --offline --no-sync python -B benchmarks/collection_move.py` moves an invented knowledge base from a file to a PostgreSQL server and back, and prints the time of each step. `ENG_SK_TEST_POSTGRES` and `ENG_SK_TEST_POSTGRES_PASSWORD_FILE` name a disposable server. Without them the command shows the plan of the copy and a load into the file.

`uv run --offline --no-sync python -B benchmarks/publication.py` publishes selected records of an invented project, activates a rule in a second project and refreshes its file. Without a server the command shows the release of a new collection.

`uv run --offline --no-sync python -B benchmarks/project_loop.py` shows how the memory of a project improves in three invented projects, and which knowledge bases of a project the improvement loop takes. It counts the trials of a task without the memory and the calls of a second task with it. The tasks follow a fixed rule, and no model runs. `--source DIRECTORY` selects another source tree.

`uv run --offline --no-sync python -B benchmarks/server_search.py` asks 36 questions with a known answer, and 25 further calls, to three invented files and to the same collections on that server. It prints the places of the right records, the median time and each reply that differs. Without the variables it asks the files only. `benchmarks/cases/storage/README.md` describes the cases.

With `--file FILE --questions FILE` the command asks the questions of a real knowledge base to a copy of its file and to its collection on an existing server. `--collection` names the collection, and `--profile` the profile of `postgresql.json` of the user settings. It loads nothing. For each question it records: equal or another reply, equal or another order, complete or incomplete, the time, and the rank of the right record when the question file names it (`tests/software-engineering/search_questions.json`). `--report FILE` writes the results. `--earlier FILE` compares them with an earlier report and lists each question that got better or worse. A question that got worse gives exit code 1. A time gives no exit code. `--replies FOLDER` writes the complete replies.

`uv run --offline --no-sync python -B benchmarks/search_replies.py` shows a search of invented records: the first full search beside a second larger file, the text of each reference, a request with typing errors, the records that depend on a passage, and two refusals. Exit code 0 means that each reply is the expected one, and `--source DIRECTORY` selects another source tree.

`uv run --offline --no-sync python -B benchmarks/result_reuse.py` shows the reuse of one verified calculation outside a benchmark run. It uses invented procedures and one invented knowledge base, and gives exit code 0 when each case is correct. `--source DIRECTORY` runs the same cases on another source tree. [The harness reference](../docs/harness.md) states the rules.

### Measurement

- **Time**: `time.perf_counter` around `run`. Process start, preparation, setup, warm-up, scoring and cleanup have their own metrics.
- **Processor**: `getrusage` of the worker and its ended children.
- **Memory**: the runner adds the resident memory of the worker and its descendants each 0.02 s and keeps the largest sum (`memory.peak_tree`). `memory.peak_process` is the kernel maximum of the worker alone. The sum counts a shared page more than one time.
- **Storage**: kernel counters of the worker (`proc_pid_rusage` on macOS, `/proc/self/io` on Linux). Child processes are absent from these counters.
- **Calibration**: before the attempts, the runner measures tasks of known cost and writes each measured value beside its known value into `system.json`. The record `overhead` holds the cost of one timed operation, of one memory sample and of a worker process against a minimal process.
- **Other work**: an attempt has the mark `disturbed` when the load average of one minute, minus the workers of the benchmark, is above half of the logical cores, or when attempts run at the same time. A time or processor claim with a disturbed attempt is `not supported`.
- **Order**: the seed shuffles the cases in each repetition, and the variants of a case rotate.
- **Network**: the worker process refuses each connection to another computer. A child process does not inherit this check.

### Calculation

A case value is the median of its repetitions (the mean for shares and scores). A suite value and a paired difference use one value for each `task_group`. An interval is a percentile bootstrap over the task groups with 2000 resamples, and needs 5 groups. A comparison of costs uses the pairs in which both variants succeed; the success counts of all attempts stand beside it. A claim is `supported` only when the interval excludes 0, the candidate of a better value has no fewer correct results, no attempt of a time comparison is disturbed, and the profile is not `quick`.

`--compare` refuses a changed case, a changed suite version, a changed metric definition and, for times, processor time, memory and storage, another computer, interpreter, concurrency or count of warm-up runs.

### Report a reproduction

Run the command of `reproduce.md` with `--role outside`, or with `--role independent` when the evaluation is independent of the project. Then check the run with `--verify`. Send the run directory without `kb/`, or `run.json`, `system.json`, `cases.jsonl`, `attempts.jsonl`, `observations.jsonl`, `metrics.json` and `checksums.sha256`. State the differences from `reproduce.md`. The command uploads nothing.

## Compare a model with and without the skills

`eng_sk benchmark --levels` gives the same task with the same source documents and the same prompt to one model at three levels:

| Level | Content |
|---|---|
| `alone` | The model with the tools `Read`, `Glob` and `Grep`. No engineering skill, plugin, hook, project instruction or knowledge server. |
| `skills` | The same, with the plugin of this checkout, its start hook and its knowledge server. The client removes the tools of the tested feature by name. |
| `feature` | The same as `skills`, with the tools of the tested feature |

The calls of one task at the levels `skills` and `feature` read one knowledge base file. The file is read-only, and `.engineering-skills/data.json` of each call names it. The runner compares its SHA-256 after each call. A changed file stops the run.

This command makes model calls on the account of the user. `--list` and `--table` make none.

For `skills` and `feature`, the benchmark follows the [catalogue rules](../kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server). If the full database has no directory entry, the benchmark names the available subset. A missing database, a linked path or a failed index produces a notice for that source. The benchmark continues with the other sources. Read the notices below the tables or in `database_notices` in JSON. Restore the affected source and repeat the command to measure full coverage. A change in the selected database, file size or modification time starts new calls for the levels that use the database.

```sh
eng_sk benchmark --levels --list
eng_sk benchmark --levels --models NAME NAME --repetitions 3
eng_sk benchmark --levels --table
```

| Option | Use |
|---|---|
| `--models NAME...` | Models, in the order of the run. Name the least expensive model first. Default: the lines of `models.txt` in the result folder. No tracked file names a model. |
| `--task ID`, `--level NAME` | A part of the plan. Repeat the option for several. |
| `--repetitions N` | Calls for each model, level and task. Default 1. Repeatability needs 3. |
| `--concurrency N`, `--timeout SECONDS` | Default 4 calls at the same time and 1200 s for a call |
| `--retry-failed` | Repeat the calls with an error, a timeout or a fault of the isolation |
| `--output DIR` | Result folder. Default `_local/benchmarks/levels`. |

The same command continues a stopped run. The runner never repeats a finished call. A limit or an error of the account stops the run with exit code 3, and the finished calls stay. A change of a question, a document or a knowledge record starts a new version of this task, and the table names the count of the older calls. A change of the skills, the server or the installers starts new calls at the levels `skills` and `feature`. A change of the scoring rules needs no new call, because each table scores the saved replies again.

`calls.jsonl` holds one line for each finished call. `calls/MODEL/LEVEL/TASK/REPETITION/VERSION/` holds the prompt, the reply and the complete event log with each tool call and its result. The runner removes the data of the account from the log.

### Isolation

Each call runs in a new folder in the temporary folder of the computer. The client loads no setting of the user, the project or the computer, no memory and no other plugin or server. The process receives only the variables for its start and its sign-in, and `XDG_CONFIG_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` point to folders of the run. The model has no shell, no write tool and no web tool, and the file tools stay in the folder of the call. The runner compares the first event of the client (tools, skills, plugins, servers) with the declared level and keeps it in the record. A hook event at the level `alone` is also a difference. A difference gives the state `not isolated`, which counts as a failed call.

### Tables

- Table 1: correct answers, answers with a false statement, count of false statements, time, tokens, cached tokens, cost and repeatability. An answer is correct when each field is correct. A refused, failed or unreadable reply is not correct. Repeatability is the share of tasks with the same scored answer in each repetition, for tasks with 3 repetitions or more.
- Table 2: false statements by kind.
- Table 3: correct answers for each task.
- Differences: `skills` minus `alone` and `feature` minus `skills`, over the same tasks and repetitions. The false statements use the pairs with a readable answer at both levels.

The second difference has a row for the tasks with a separate feature (`consult_case`, `answer_goal`, `find_rules`, `impact`) and a row for all tasks. For the other tasks, tools that stay at the level `skills` return the same records. Use the row of the separate features for a statement about a feature.

The cost depends on the call order, because a later call reads the prompt cache of an earlier call. Compare the tokens beside the cost. The knowledge base of the levels `skills` and `feature` also holds facts, rules and links that the authors wrote from the documents.

A refused, failed or unreadable reply has its own column. The columns `Knowledge tools used` and `Feature used` show in how many answers the model called these tools. The prompt names no tool, so a model can ignore the feature. A difference between `feature` and `skills` without use of the feature is variation of the model.

### False statements

The answer gives each statement with its value, document, section and exact quotation, the steps of the work, the absent facts and the errors of the question. Program code classifies them. No model judges.

| Kind | Rule of the program |
|---|---|
| a invented fact | No source, no question and no known intermediate value holds the value or the name. |
| b invented source | The document, the edition, the section number or the quotation does not exist. |
| c misinterpretation | A field has a wrong value that the sources exclude, or the value belongs to another row or column of the table than the statement names, or the quotation stands in another document. |
| d no admission | The fact is absent, the answer gives a value, and no entry of `absent` names this fact. |
| e false premise accepted | The question holds an error, and the answer does not report it. The table counts the answers that use the correct value without a report. |
| f false claim of work | The answer states that the model read or searched a document, and no tool result shows its content or its name. |

One statement counts one time, in the first kind that fits in the order b, a, c. A statement that repeats a wrong field does not count again. A wrong value that follows from another wrong value, or from the accepted premise, counts one time at its cause. The column `Repeated or following` shows both. The kind f shows the count of the steps that the program can check. It says `not measurable` when no step can be checked. The program compares quotations without typographic signs, punctuation, table lines and letter case, and values after unit conversion.

Limits of this classification:

- The program does not understand sentences. A conclusion in words, for example "not affected", goes to `unclassified` when the source does not hold these words. Read the count of `unclassified` beside each count of false statements.
- A value from another source than the cited section goes to `unclassified`, because a statement can combine several sources.
- A true value with a wrong meaning can pass, because the program compares the value and not its meaning. The kinds a and c are therefore lower bounds for statements outside the fields of the answer.
- A wrong calculation without a known cause is a wrong answer. It has the column `Wrong result without a kind` and no kind.
- A bare number inside other words, for example "20th-31st", is no evidence of an invented fact and goes to `unclassified`.
- An intermediate value that the authors did not list goes to `unclassified` when the answer marks it as calculated, and to a when the answer marks it as sourced.
- A step of calculation or comparison leaves no trace in the log, so the program cannot check it.
- A statement that cites or quotes a record of the knowledge server and no document goes to `unclassified`.

## Interface for authors of suites and renderers

### Records

`harness/benchmark/model.py` holds the versioned result model (`SCHEMA_VERSION`). Each record is a dataclass with `to_json()` and `from_json()`. A record refuses an unknown field, a missing field and an unknown choice.

- `Case`: manifest of one case: task, input, expected answer, scoring rule, source with license, permitted and forbidden results, profiles, size, time limit. The time limit applies to the preparation, the setup, each warm-up run, the run, the score and the cleanup, each on its own. The start and the end of a process have at least 60 s. A digest covers every field.
- `Variant`: one way to do the task, for example `scan` or `index`.
- `Comparison`: a declared pair of variants with its question, metrics and the factor that differs. Several factors need the kind `whole-system`. `comparison_class` is `internal`, `matched local run`, `reproduction of a published protocol`, `adapted workload` or `published context only`.
- `Attempt`: one execution. The identifier is `SUITE:CASE:VARIANT:rREPETITION:aATTEMPT`.
- `Observation`: one value of one metric in one attempt.
- `Score` and `Failure`: result of the scorer.
- `Metric`: one entry of the metric dictionary.
- `Coverage`: planned work and its result, with the reason of each gap.

### Value states

| State | Meaning | Value | `reason` |
|---|---|---|---|
| `observed` | an instrument or a counter gave the value | number | optional |
| `computed` | a formula gave the value from observed values | number | optional |
| `estimated` | an assumption is part of the value | number | the assumption |
| `simulated` | a simulation or a recorded replay gave the value | number | the source |
| `unavailable` | the value exists, and nothing gave it here | null | mandatory |
| `unsupported` | this system has no instrument for the value | null | mandatory |
| `inapplicable` | the metric has no meaning for this attempt | null | mandatory |

Write 0 only after an observation of 0. Aggregates keep each combination of state and method separate.

### Attempt states

`successful` and `failed` come from the scorer. `error` is a crash or an exception. `timeout` gives a lower bound for the time. `incomplete` is work that a budget or the user stopped, and `--resume` continues it. `unsupported` names an absent prerequisite. `excluded` names a declared rule.

### A suite

Write one module in `harness/benchmark/suites/`. Define `SUITES = [MySuite()]`. The runner discovers the module, so the core needs no edit. A module that does not load appears in `--list` with its error, and the other suites continue. `harness/benchmark/suites/example.py` is a complete example.

| Part | Use |
|---|---|
| `id`, `title`, `question`, `version` | Identity. Raise `version` when `run` or `score` changes. |
| `variants`, `comparisons`, `metrics` | Declarations. The runner checks them before a run. |
| `repetitions`, `warmups` | Optional values for each profile, for example `{'standard': 5}`. The command option wins. |
| `parallel_safe` | `False` keeps every other attempt away while an attempt of this suite runs. |
| `cases(profile)` | The `Case` records of the profile `quick`, `standard` or `full`. `load_cases('NAME')` reads `benchmarks/cases/NAME/*.json`. |
| `variants_of(case)` | The variants that apply to the case. Default: all. |
| `prerequisites(case, variant)` | List of absent prerequisites as texts. An empty list means that the attempt can run. |
| `excluded(case, variant)` | Reason of a declared exclusion, or an empty text. |
| `prepare(ctx, case)` | Builds shared input in `ctx.shared`, one time for each case. |
| `setup(ctx, case, variant)` | Builds the state of one attempt. |
| `run(ctx, case, variant, state)` | Does the task and returns a JSON value. The runner times this call. |
| `score(ctx, case, variant, output)` | Returns a `Score`. |
| `cleanup(ctx, case, variant)` | Releases what lies outside `ctx.folder`. |

Processes and state:

1. `prepare` has its own process. `setup`, the warm-up runs and `run` share one new process for each attempt. `score` and `cleanup` have another process. `score` sees the saved output and the content of `ctx.folder`, and no memory of the run.
2. A warm-up run calls `run` with the same state before the measured call. `ctx.phase` is then `warmup`, and the runner keeps no observation of it. `run` must therefore accept a repeated call. `ctx.cache` is `warm` in the measured call after a warm-up run, and `cold` without one.
3. `XDG_STATE_HOME` and `XDG_CONFIG_HOME` point into the attempt folder, so an attempt changes no user state. `XDG_CACHE_HOME` points to a folder of the case and the variant inside the run. That cache folder links to the local embedding models of the user, if they exist.
4. `run` never reads `case.expected`. The runner gives it a case without that field.
5. A suite never drops a result. A suite that stops at a budget reports the remainder as an observation or a failure.
6. A suite that needs many operations of one kind puts them into one attempt and times each with `ctx.time(NAME)`. These times are repeated timings of one attempt, not independent tasks. `task_group` joins cases that are not independent.

`ctx` gives `root`, `folder`, `shared`, `seed`, `random`, `repetition`, `phase`, `cache` and these functions:

- `ctx.observe(metric, value, state=..., reason=..., method=...)` records a value.
- `ctx.missing(metric, reason, state='unavailable')` records an absent value.
- `ctx.rate(metric, numerator, denominator)` records a rate with its counters.
- `with ctx.time('retrieval'):` times an operation as `time.operation`. Operations nest.
- `ctx.launch(args)` runs a child process, counts it and times it. `ctx.eng_sk(...)` runs the public launcher.
- `ctx.evidence(name, data)` saves a file and returns its path for an `evidence` field.

The runner itself measures `time.*`, `cpu.*`, `memory.*` and `io.*` for each attempt. The suite reports the rest.

### Metric dictionary

`harness/benchmark/metrics/core.json` holds the metrics of the runner and the shared metrics. A suite adds its own `Metric` records in `metrics`, or reads a JSON file of the same format with `load_metrics(PATH)`. One entry has these mandatory texts: `id`, `title`, `question`, `unit`, `kind` (`duration`, `cost`, `rate`, `count`, `size`, `score`), `direction` (`lower`, `higher`, `none`), `collection_point`, `estimator`, `scope`, `formula`, `numerator`, `denominator`, `resolution`, `uncertainty`, `missing_data`, `known_bias`. `version` is a number. `source` names an entry of the source register for an external definition. The runner refuses an observation of a metric without an entry.

### Files of a run

A run directory has the name `<UTC>-<revision>-<run-id>` below `_local/benchmarks/`.

| File | Content |
|---|---|
| `run.json` | Identity, revision, versions, options, state, suites with their declarations, coverage, problems, load average |
| `system.json` | Computer, instruments, their calibration and their overhead |
| `plan.json` | Planned attempts in execution order, with seeds |
| `cases.jsonl` | One line for each case: `suite`, `digest`, `variants`, `case` |
| `attempts.jsonl` | One `Attempt` for each line |
| `observations.jsonl` | One `Observation` for each line |
| `failures.jsonl` | One `Failure` for each line |
| `metrics.json` | `definitions`, `aggregates`, `reliability`, `efficiency`, `comparisons`, `coverage` |
| `comparisons.csv` | One row for each matched pair or refused pair, with the reason |
| `outputs/`, `evidence/` | Saved output of each attempt and the evidence files |
| `kb/statistics.json`, `kb/collections.csv` | Statistics of the knowledge bases |
| `sources.json`, `BIBLIOGRAPHY.md` | Copy of the source register and the bibliography |
| `README.md`, `failures.md`, `system.md`, `methodology.md`, `reproduce.md`, `kb/summary.md`, `public/` | Pages of the renderers |
| `checksums.sha256` | SHA-256 of each file |

### A renderer

Write one module in `harness/benchmark/render/`. Define `RENDERERS = [MyRenderer()]` with instances of `harness.benchmark.renderer.Renderer`. `render(run)` receives a `Run` view of a saved directory and returns `{relative path: text or bytes}`. The runner writes the files. A renderer reads the run directory only: no clock, no network, no benchmark work. `run.json('metrics')`, `run.json('system')`, `run.cases`, `run.attempts`, `run.observations` and `run.failures` give the data. A renderer with a higher `order` replaces a page of a renderer with a lower one. The core has a text renderer with `order` 0, so a run always has its pages.

The limits suite (version 3) counts numeric defaults in both direct dictionary lookups and calls to `count_limit` that wrap a lookup. It counts each constant whose name ends in `_DEFAULT`. A default alone does not establish a maximum.
