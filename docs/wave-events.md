# Record and replay Wave observations

A project without a capture setting receives no attribution warning and no automatic configuration. With capture enabled, an unavailable command contract still produces a warning.

Engineering Skills producers can record observed operation metadata in the project’s private Wave event store. Producers keep request text, response text, secrets and source contents out of the store. A receipt can contain caller, receiver, original request, project, thread, goal revision, attempt, loaded contract, declared scope, observed endpoints, outcomes and metric provenance. The recorder accepts incomplete observations. A producer can supply separate receipts for actual use, an independent check, user intervention and effect.

```mermaid
flowchart LR
    P[Project producer] --> E[Private immutable event receipts]
    E --> R[Statistics rebuild]
    H[Historical iteration reports] --> R
    D[DreamOn cumulative projection] --> R
    R --> S[Derived SQLite statistics]
    S --> W[Wave receipt and attempt report]
    S --> I[Iteration report]
    T[Selected native session and turns] --> N[Private response usage report]
    U[Native turn counters] --> N
    C[Declared comparison and independent evidence] --> M[Matched comparison reader]
```

## Read native response usage

Run `python -B kb/loop_statistics.py native-usage --transcript ABSOLUTE_JSONL_PATH --session SESSION_ID --turn TURN_ID --cutoff ISO_TIMESTAMP` on an authorized, owner-held transcript. Repeat `--turn` for each selected turn. The cutoff requires a time zone. Keep the output private. The reader scans the selected file without importing its contents into SQLite.

Use `response_lines` to reopen each response by ID and line. The reader counts a repeated ID once and excludes conflicting values. Inspect missing turns, unreadable lines and per-field coverage before using totals. Each coordinator group reports its model and recorded effort. A turn with multiple model groups has no individual group reconciliation. Compare the observed sums with the turn counter at the reported line. Never add cumulative counters, cached input or reasoning subtotals to the response totals. Automatic reviews and separate worker sessions have their own results. The native counts alone establish no cost, per-change allocation or owner labor.

## Project receipts

Project producers write private receipts. The statistics rebuild combines those receipts with the existing iteration reports and DreamOn projection. The matched comparison reader consumes its declared cohort and independent proof sources.

## Record an observed operation

Call `harness.wave_events.capture` from the producing boundary. Supply an event ID and producer and reuse the same event ID on an exact retry. Each observed attempt has one attempt ID. Give actual retries their own attempt IDs. If several goals use one producer operation, supply that attempt once and use a map from original goal ID to exact revision for the observed goals. Give each metric an observed value, unit, source and accounting basis when available. Use a scope that identifies the measurement population. Leave unknown values unset.

The recorder uses the `wave-events` directory under the private project data directory first and the project temporary directory second. Keep both locations outside version control. The recorder writes one owner-private file for each receipt, verifies both locations during replay and ignores unpublished `.part` files. A successful fallback retains the first storage error. When both writes fail, the producer receives an `UNAVAILABLE` receipt and continues its engineering operation. The caller can retain that receipt in its existing authorized error channel. An authorized retry with the same event ID preserves the same observation identity.

Give a correction its own event ID and a `corrects` reference to the preceding event ID. Preserve the prior attempt, producer, request, thread, scope and original goal revisions. Supply the complete corrected observation, including any fields that remain valid. Replay retains both receipts. A branch of competing corrections leaves the preceding event effective and lists the unresolved corrections. Conflicting receipts with the same event ID invalidate the affected metric until evidence resolves the conflict.

## Interpret hook and process measurements

Match a live hook route to its final transport observation by the incident submission ID and the CLI attempt ID. The incident route measures the earlier serialized projection. The transport boundary measures the final UTF-8 producer wire. Retrying one host submission retains its submission ID and creates a new attempt ID. A missing or uncaptured submission has no correlation receipt. Neither producer measures the bytes a resident model actually received.

A single CLI process reports its lifetime resident-memory high-water mark in bytes. Linux reports the original counter in KiB and macOS reports it in bytes. On Linux, the boundary reports changes in the current process's kernel storage read and write counters when both readings are available. These counters exclude child processes and are not counts of logical payload bytes. Unsupported counters stay absent. Shared MCP requests carry no per-request attribution from process-wide memory or disk counters.

## Rebuild and read the derived statistics

```sh
uv run --offline --no-sync python -B kb/loop_statistics.py build
uv run --offline --no-sync python -B kb/loop_statistics.py wave
uv run --offline --no-sync python -B kb/loop_statistics.py wave --cutoff '2026-01-01T10:00:00+00:00'
```

`build` adds Wave receipts to the private `improvement-statistics.sqlite3` database. It retains existing iteration tables and the DreamOn summary. The build report lists unreadable paths and names any Wave receipts it retained from the prior SQLite file when replay could not reopen the corresponding input. Correct the named storage or input condition and run `build` again. The rebuild replaces the output only after it writes a complete replacement database. Keep the durable receipt directories even when recreating the SQLite file.

## Pack the receipts of finished days

The end of each manual DreamOn run packs the receipts of each finished UTC day. The date is the UTC date of the file time. The program puts the receipts of one day into `wave-DATE.jsonl.gz` in the same directory. Each line holds the name and the exact bytes of one receipt file. The program writes the new file, reads it back, compares the digest of each receipt and removes the single files last. The receipts of the present day stay as single files, and a damaged receipt stays as a single file.

Replay reads both forms, gives each receipt once and keeps the path of the single file as its identity. That path names no file after the pack. Read the receipt in the packed file by its name. A retry of an exact observation finds its receipt in a packed day and writes no second one. Replay names a damaged packed file and returns the receipts that it can read.

Use repeated `--scope LABEL` options for an exact union of recorded text labels. Use `--thread ID` for the exact recorded project session. Use `--operation NAME` for a structured operation, transport caller or recorded tool. For example, `wave --thread fix-wave-11 --operation project-hook-evidence` includes the matching Action MCP starts. The reader joins an effective terminal to its start by project, thread, kind, producer, scope, connection ID and attempt ID. Older records without a connection ID retain their original scope. A late terminal cannot assign an operation to an earlier start at the cutoff. Each transport attempt shows the start and terminal counts in the selected interval. Zero starts means there is no matching start in that selection. A returned transport alone cannot establish that the consumer used the result. For example, `wave --scope wave-11-retained/dreamon-stage` selects the retained stage observations. A text label and a structured operation are different scope types. Applying both filters gives an empty intersection.

The inclusive `--since ISO` and `--cutoff ISO` bounds use receipt time with a timezone. The reader resolves corrections and conflicts across all receipts through the cutoff before filtering the effective observations. A correction inside the interval can refer to an earlier original. A conflict outside the requested scope can invalidate an observation inside it. In a filtered report, `receipts` includes matching late arrivals, `late` identifies them separately and `events` contains only matching receipts within the interval. Replay diagnostics describe the database build.

`wave` lists the original receipt paths and digests, effective observations, conflicts, unresolved corrections, late receipts and known metrics per recorded attempt and scope. The cutoff applies to receipt time. The report lists later receipts as late and keeps earlier known values. A missing attempt ID leaves the event visible without adding it to a total. A missing original goal mapping leaves that attribution unavailable. The report groups values by unit, accounting basis and observation status. It takes the maximum of recorded peak-memory values for the same group. It leaves whole-Wave totals empty without population evidence.

## Compare matched observations

Read the matched before and after comparison for the declared cohort and its digest.

```sh
eng_sk workflow-usage --cohort COHORT_ID --cohort-digest SHA256
```

A comparison can include separate `prompt_wire_bytes` and `response_wire_bytes` tolerances. The reader reports their separate byte differences when both arms have compatible measured bytes and complete producer census evidence. Treat encoded stage bytes, UTF-8 request envelope bytes, UTF-8 prompt bytes, UTF-8 response bytes, provider tokens and currency as distinct quantities. The report retains known partial expenditure when evidence does not support a cost-per-verified-solution value. It reports repeatability receipts and decision traceability separately.

The existing [goal comparison](../kb/IMPROVEMENT-LOOP.md#compare-independently-verified-goals) uses predeclared policy and independent evidence to assess cost per verified correct solution, elapsed time to verified success and verified success. The event store supplies observations and preserves partial results. A recorded observation alone supplies no independent proof of a verified outcome or complete exposure, attempt and cost populations.

## Observe ordinary DreamOn iterations

With project capture enabled, DreamOn projects its saved stage records into the private Wave event store after it commits the iteration checkpoint. Each stage uses its existing stage ID as its attempt ID. The projection preserves stage CPU, monotonic duration, managed calls, encoded payload lengths, and process-or-child memory where the stage measures them. It keeps event-cursor bytes separate from encoded stage bytes.

When an ordinary run resumes from a helper return, DreamOn records the returned assignment. When an investigation records use, DreamOn records the receiving event and independent check separately. Implementation stages record the outcome and any commit from their effect receipt. A report read does not create these observations. A resumed run reuses its saved IDs and looks up exact receipts directly. The recorder retains competing observations under the same ID for the conflict report. A storage failure leaves engineering output available and the ordinary recorder can retry the missing receipt from the saved stage.

Action and Knowledge MCP record a fresh `connection_id` for each stdio service invocation. All messages on that connection share this ID, including starts and notifications. It identifies the connection only. A missing project session stays unknown.

Action and Knowledge MCP terminal receipts distinguish the protocol method, registered tool and expected reply. Unrecognized methods appear as `unknown`. Storage diagnostics name the channel, event ID, fallback or unavailable status and error class. An unavailable receipt identifies a lost observation. It cannot supply the missing measurements.

When a Knowledge MCP call fails, the terminal receipt records the registered tool name when the reader resolved it. It also records a safe error class and the JSON-RPC code or `tool_error` for a tool refusal. This applies when a tool completes asynchronously. The receipt excludes the arguments and error prose. An unknown tool name stays outside capture. An initialized notification expects no reply. A single uncontested terminal receipt with that expectation excludes the attempt from the response byte denominator. The summary distinguishes measured, eligible and recorded attempts. Interrupted attempts and older receipts without that field remain eligible.

## Recover a missing Wave projection

If neither receipt directory accepted a Wave write, select the exact saved DreamOn iteration.

```sh
uv run --offline --no-sync python -B kb/loop_statistics.py recover-wave --iteration ITERATION_ID --session ORIGINAL_SESSION
```

Omit `--session` only if the original run had no session. The command checks current harness and capture settings and verifies the saved receiver against that project, actor and session. The saved iteration records whether capture was enabled. For an older iteration, the command checks a stage, pilot or retained observation from that run against the saved stage ID, stage producer and both timestamps. The older `dreamon-` stage prefix is accepted. A conflicting thread or receiver disqualifies a receipt both as evidence of enabled capture and as a reason to skip recovery. Older receipts can omit those two fields. It reads the saved DreamOn database without writing to it and projects only its existing observations. It preserves any earlier exact Wave receipt, including the pilot observation at its recorded scope. The command does not start a run, call a helper, apply a correction or acknowledge delivery. Run the existing statistics build separately to read the new projection.

When a transport request belongs to named original goals, the boundary retains those exact eligible goal revisions at dispatch. The receipt also identifies the loaded command contract, or the Knowledge reader's advertised tool schema. This records eligibility and contract identity. Actual use, check and effect require their own receiving evidence.
