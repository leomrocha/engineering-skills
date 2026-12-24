# Benchmark of Engineering Skills

The benchmark runs declared cases with declared variants, measures time, memory and work, scores each result with an independent scorer and keeps each raw observation. The project authors maintain the benchmark and selected the cases. This page describes the commands, the interface of a suite, the interface of a renderer, the metric dictionary and the files of a run.

## Interface for authors of suites and renderers

### Records

`harness/benchmark/model.py` holds the versioned result model (`SCHEMA_VERSION`). Each record is a dataclass with `to_json()` and `from_json()`. A record refuses an unknown field, a missing field and an unknown choice.

- `Case`: manifest of one case: task, input, expected answer, scoring rule, source with license, permitted and forbidden results, profiles, size, time limit. A digest covers every field.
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
