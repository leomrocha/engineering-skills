# Engineering operation launcher

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

The local operator runs `scripts/eng_sk.py` from the package or the project binding. The CLI controls authorization. A host that gives a model unrestricted access to the operator shell, user state or project configuration can bypass this boundary. Restrict those paths and the shell in the host. The knowledge service continues to answer read-only queries.

**On this page** — [Capture workflow evidence](#capture-workflow-evidence) · [Installation and controls](#installation-and-controls) · [Stage and recover an installed CAD reader](#stage-and-recover-an-installed-cad-reader) · [Read task status and scoped recall](#read-task-status-and-scoped-recall) · [Delegate a part of a request and check the return](#delegate-a-part-of-a-request-and-check-the-return) · [Authorize a stage and check a repeated result](#authorize-a-stage-and-check-a-repeated-result) · [Compare engineering procedures](#compare-engineering-procedures) · [Register a project procedure](#register-a-project-procedure) · [Optional model dispatch](#optional-model-dispatch) · [Receipt conflict notices and decisions](#receipt-conflict-notices-and-decisions) · [Upgrade existing callers](#upgrade-existing-callers) · [Benchmark source identity](#benchmark-source-identity) · [Host limits](#host-limits) · [Select questions and assess individual characteristics](#select-questions-and-assess-individual-characteristics)

## Capture workflow evidence

Run `eng_sk capture todo` to read [failure observations](failure-observation.md). The [statistics reader](wave-events.md) can rebuild the SQLite report from private event receipts. The CLI and MCP adapters count UTF-8 bytes for each request and response they observe. A request envelope includes protocol data. Only a model adapter can measure its actual prompt. A missing capture destination affects the receipt. The command still returns its own result.

The operator can record host submissions, router outcomes, interaction signals, operation outcomes and each use of stored knowledge in one owner-private Markdown file below the `_local/` folder of the project. A second step turns the events into entries of the [project log](#installation-and-controls). The capture is off without a valid setting. Turn it on, read its state and turn it off with one command each:

```sh
python -B .engineering-skills/run.py scripts/eng_sk.py capture on
python -B .engineering-skills/run.py scripts/eng_sk.py capture status
python -B .engineering-skills/run.py scripts/eng_sk.py capture off
```

`capture on` creates each absent file with owner-only permissions: `.engineering-skills/capture.json`, `_local/workflow-evidence.md` and the project log `_local/project-log`. It keeps each existing file. `capture off` without a setting stores the setting off and creates no other file. `--log FOLDER` selects another project log below `_local/`. `capture off` keeps all files. `capture status` gives the count of `events`, the `log`, the events that `waiting` counts because no log entry step has read them, and the time of the `last_submission`. Without a submission, the prompt hook of the client sends no event.

`capture status` reports `collector.project_identity_mismatch=true` when the local collector database holds receipts for a different project identity. A project folder move can cause this condition. The collector reports its counts and latest receipt for the current project identity and keeps the earlier receipts in the database.

The setting `.engineering-skills/capture.json` holds four keys. `log` and `message_text` are optional:

```json
{"enabled":true,"path":"_local/workflow-evidence.md","log":"_local/project-log","message_text":false}
```

The capture stores no text of a prompt and no question. With `"message_text":true`, the owner lets the capture store the words of each message that gives a signal, and the words of the first place of each finding in a reply. A file that the owner writes by hand needs owner-only permissions and an existing single-link destination. Capture records identifiers and operational metadata, so review them before sharing.

1. **Signals.** Fixed rules find a correction, a repeated order, missing work and an insult in the user's message, in English and in French. Quoted text, code and text that the client writes give no signal. A message in another language gives none. The rules compare words. A condition ("if your result is wrong"), an agreement ("that is exactly what I asked for") and a statement on a machine give no signal. A correction without a word of a rule stays without a signal, so the count of signals is no count of all corrections.
2. **Use.** Each call of `recall`, a procedure command, `status`, a search, a rule, an inference or an exact read of a record gives one `use` event, in the launcher and in the knowledge server. A call that the argument check of the server refuses gives none. It holds the name, the outcome (`found`, `no match`, `incomplete` or `refused`), the total, the time in seconds, and the record IDs of the call and of the reply.
3. **Reply check.** `capture check` reads a reply of the assistant from standard input and finds three cases: a sentence that says that a point waits for the owner without a direct `QUESTION:`, a point that a `decision` entry of the project log settles, and passive wording. The check for a waiting point reads English and French, also in forms such as "I need your go-ahead" and "your call". The check for passive wording reads English only. The prompt hook checks the last reply before the prompt in the same way when the client names its transcript. The comparison with a decision uses shared words, so its entry has the outcome `not confirmed`.
   For example, when a reply contains two passive constructions, `capture todo` shows one group and both `spans`. Each span gives a stable ID, detector and zero-based character offsets with an exclusive end. The group links to its source event when available. With `message_text` active, the private event also stores exact excerpts in `excerpt_json`. A changed span on replay creates a conflict and leaves the original intact. Check the original reply and both sets of offsets before resolving the conflict. Earlier events may only give the first location.

   Read `detector_checks` in the check result or latest collector receipt even for a clean reply. The receipt gives the deterministic rule revision and language coverage, the English parser status and its library version when available. A missing parser leaves deterministic checks active.
4. **Log entries.** `capture collect` adds one `interaction` entry for each message with a signal, one `failure` entry for each failed operation and each kind of finding, and one `correction` entry for a verified retry. A failure and its retries share one `case`. The prompt hook starts this step as a separate process after its reply. The project log stores the position of the last event with each entry, so a repeated or a stopped call adds no entry twice. The step starts the compaction of the project log when enough entries wait.

In a project with an installed runtime, only this runtime and the plugin write events. A test or a script that starts from the source files of the project writes no event and no entry into its project log. DreamOn capture and each other writer of the project log keep the complete text of an entry. The reply of `append` lists each line that can hold a private value in `warnings` with `field`, `line` and `reason`: an access value, the start of a key, an email address or a name of the user. The reply of `capture collect` gives the same rows with the reference of the entry in `ref`. A sentence such as "The token is stale" gives no warning. The search finds no password of lowercase letters only without quotes or a sign such as `:` or `=` before it. `extract` and `share.py` still test each text that leaves this computer. The words of a message in the event file stay as the owner setting `message_text` permits them.

A check of a program has one of two functions in `harness/checks.py`. `require(condition, reason)` stops the work. It belongs to four cases: a write that would damage or overwrite data, a missing permission of the owner or a function that the owner turned off, an input that the program cannot read, and a real external error such as a server that does not answer. `check_warning(condition, reason)` names the problem and the work goes on. It returns the truth of the condition. It writes one line `WARNING: FILE:LINE: REASON` to the error output, so a JSON reply on the standard output stays valid. The knowledge server puts the same text into `warnings` of its reply. The programs of `kb/` import the functions from `kb/checks.py`, which also works in a folder without `harness/`.

In a project with an active capture, each place with a warning gives one `check.warning` event for each process. A program that ends with an error as its final reply gives one `check.stop` event. A refused call of the knowledge server gives one too, with the word `VALUE` in place of each argument text. A refused command of the project log gives one, and `kb/extract.py` gives one for each file type without a reader in a run. Both events hold `place` and `reason`. DreamOn consolidate counts these events of all sessions and writes no log entry for them. Each function with a stop is one finding of the check `check.stop`, and each function with a warning is one finding of `check.warning`. The count of the finding is the number of its events, and its text gives the different reasons as examples, 100 at most, with their total. The finding with the highest count goes first. A warning goes after each stop, because the work goes on after it. A level of the bug replaces this order. The event names the function in `function`. An earlier event holds the line only, and the present program gives the function of the line. `permitted` of the event marks a stop that the type of its error proves as one of the four cases, and no run takes such a stop. Most stops are a `ValueError`, which proves nothing. So the text of each other stop names the four cases, and the agent reads the place first. A log entry with the ID of the finding in `case` ends the finding, and only later events count. After the `outcome` `fixed`, the next stop opens the finding again. After `obsolete`, a later stop with the same reason stays closed as `permitted`, and only another reason opens the finding. DreamOn compares the reasons without quoted texts, numbers and paths. DreamOn writes the entry of its own correction. When the count fails, the reply names the error and each other finding goes on.

A write command of `kb/ontology.py` and a write of `kb/load_sources.py` leave one `operation` event before the write and one after it when their working folder belongs to a project with an active capture. Both events hold the operation, its ID in `attempt_id`, the database and the digest of the input files. The second event has the status `COMPLETED` with the counts `written`, `refused` and `waiting` that the command gives, and `undecided`: the occurrences that the write added without a chosen meaning. A failed write has the status `FAILED` and its error class. A start without a second event names a write whose process stopped. In a folder without `harness/incidents.py`, the write goes on, leaves no event and prints one line that starts with `WARNING`.

At 16 MB, the event file becomes a part with the name `workflow-evidence.md.000001`, and the next event starts a new event file. `capture collect` compresses each part whose events it has read, checks the copy and removes the raw part. The readers join the parts and the event file in their order, so each stored position keeps its meaning. Keep each part: a reader names an absent or damaged part and gives no events until the part is back. The writers continue. `workflow-evidence.md.lock` protects the change of a name.

A capture failure changes no reply of an operation. `capture collect` repeats a stopped step. `capture collect --compact` also compacts the project log when an entry waits.

Use `eng_sk workflow-usage --request-id reported:ID` to match a journal record to its capture events. Compare `reported_links` with the event ID in the project log. Only the matching project, actor, session and revision can supply the link. An empty list gives no evidence about the cause or responsible file.

After an upgrade, `capture collect` checks earlier captured failure reports against the committed project log, including its verified archives. It preserves an existing reference and appends a missing entry only when the capture identifies one event and the committed log can establish that the event has no entry. The result counts those entries in `recovered_report_links`. A missing log range or conflicting event leaves a diagnostic in `coverage.pending`. Collection continues with independent entries and checks the deferred event again after its capture frame or the affected log evidence changes. When the original capture event is missing, DreamOn can still analyse the owned journal observation and leaves its project-log reference unavailable.

Read aggregate evidence with the installed command:

```sh
python -B .engineering-skills/run.py scripts/eng_sk.py workflow-usage
python -B .engineering-skills/run.py scripts/eng_sk.py workflow-usage --request-id REQUEST_ID
python -B .engineering-skills/run.py scripts/eng_sk.py workflow-usage --goal-id GOAL_ID
```

Use `operations.by_operation` for the purpose, attempts, transitions, outcomes and timing of each operation. The purpose comes from the current command catalog or the report writer role. A start and return with the same attempt identity count once. `RETURNED` records delivery by the producer. Only a recorded verification yields `VERIFIED`. Conflicting terminal outcomes count as `CONFLICT` and a lone start counts as `UNCLOSED`. Compare `timed` with `attempts` before using the sum. The existing caller, request and goal counts describe transitions.

The observation window includes reads. Use `read_timing` for the whole selection and `read_timing.by_family` for each family. Compare `timed` with `calls`. The report sums known durations in `observed_s` and gives `elapsed_s` only with complete timing. Concurrent reads can overlap. These sums measure work, not time to success.

Use `dispatch_usage.token_subtotals` to read each token count across models. For example, an input row with `observed=120`, `measured=2` and `eligible=4` accounts for 120 input tokens from two of four attempts. Inspect `missing`, `invalid` and `conflicting` before comparing totals. The reader counts the valid canonical value once and uses an alias only when the canonical value lacks a valid count. A measured attempt can also carry a conflict or invalid alias. It reports `UNKNOWN` when no attempt supplies a usable value. A measured zero counts as an observation. Check the original response records for gaps. Do not retry a paid call to fill a reporting gap.

`dispatch_usage.by_model` groups attempts by response model, provider model version when available, deployment revision, billing unit and rate version. The current launcher can identify the deployment while the provider model version remains unknown. Each metric in `coverage` counts observations out of `attempts`. Use `observed` for partial sums. The report gives complete totals only when every attempt supplies the metric.

`cost_per_verified` divides the group's entire charge, including paid failures, by its verified dispatch count. It requires a known model, deployment, billing unit and rate version, final outcomes, complete charges and at least one verified dispatch. A single goal can require several dispatches. Compare goal costs only with separate evidence of equivalent tasks and successful outcomes.

The command reads incident events and dispatch journal state. It makes no language-model request and performs no recovery. Filters are mutually exclusive. For the routes, `duration_ms` and `response_bytes` give a total only when each route event holds the value, and `UNKNOWN` in the other case. `observed_ms` and `observed_bytes` give the sum of the known values, and `timed` and `sized` give their count. `signal_languages` names the languages of the interaction signals: a message in another language gives no signal. `uses` gives for each family the count of `calls`, the `outcomes`, and `used_later`: the calls with a record ID that a later event names. `not_observed` counts the other calls, and an agent can use a reply without such an event. The report names missing evidence coverage and log diagnostics; an absent category means its corresponding events were not captured or are unavailable, not that no such activity occurred. Event timestamps bound the capture interval, not host delivery time.

The report links each captured operation event ID to a matching current-session job, available goal and procedure revision, expected and actual values, and compact evidence references. A missing or mismatched project, actor or session leaves job context unavailable. It groups the repeated failure causes of the captured events by operation, stage, procedure revision, input digest, cause and outcome while retaining every event ID and retry link. It marks identical verified operation inputs and outputs as suspected duplicate checks only when no retry link or reason appears. A reused calculation records `reused_from` and is not a duplicate check. A `VERIFIED` stage result records the caller's `reported_status` and no expected or actual value. The report marks each `VERIFIED` event without these values as `completion support unknown`. It reports completion mismatches and questions only when captured fields establish them; a question event can record `explicit_answer_available` and an evidence event ID without prompt text. Resource-use review reads a complete review record from `job.request.input.review_case` or from the input itself and calls the existing `scripts/package.py` `review_case` function in memory. Missing conditions or observed use remain `UNKNOWN`. The report does not inspect prompt text or infer absent events.

For example, after a failed measurement and a successful retry, filter by the original request. The reader counts a recovery only when it finds the earlier failure in the same request, operation, stage and goal revision. Check the original receipt for each ID in `invalid_retry_events`. The reader counts each attempt duration once. If an interval lacks a duration or two transitions disagree, `elapsed_s` shows `UNKNOWN` and `observed_s` sums only supported intervals. Without host submissions the reader cannot assess intervention coverage. Preserve partial frames when repairing capture and repeat the same event identity. The next complete event starts on a new line.

A generic CLI refusal and a structured MCP refusal can report `result`, `information` and `validity` independently. `check_scope: technical_refusal` and `result: UNDETERMINED` mean the refusal contains no evaluated engineering conclusion. `missing` lists technical inputs or conditions identified at the boundary. An empty validity list means the refusal evaluated no source validity dates. A verified task under the current owner and session includes its exact read-only status command. Other failures explain what needs correction and leave an exact continuation unavailable. Legacy Knowledge tool errors retain their text response. Versioned tool refusals carry these fields in the negotiated result.

Use `status REQUEST_ID --detail task` to inspect one launcher request and its recorded recovery reference. Use the indicated `recover`, `resume` or other task action separately when authorized. A workflow-usage report is aggregate evidence; it does not change task status or execute recovery.

## Installation and controls

Use the [project installer](../installers/multiclient/README.md) to preview managed files and digests before setup or upgrade. It supports adoption of compatible skills, recovery and disable. After setup run the commands below from the project root. For a source checkout, replace `.engineering-skills/run.py scripts/eng_sk.py` with `scripts/eng_sk.py`.

```sh
uv run --offline --no-sync python -B .engineering-skills/run.py scripts/eng_sk.py inspect
uv run --offline --no-sync python -B .engineering-skills/run.py scripts/eng_sk.py control '/eng_sk_harness status'
uv run --offline --no-sync python -B .engineering-skills/run.py scripts/eng_sk.py control 'VPN CHECK OFF'
```

The launcher stores versioned project state in `_local/state` of the project. The environment variable `ENGINEERING_SKILLS_STATE` gives another folder. The folder must remain private. Add `--session NAME` before the command to select a session. The launcher checks `/etc/engineering-skills/policy.json`, project `.engineering-skills/policy.json` and ancestor instructions at each effect. Use explicit policy for mandatory requirements. The parser reads each sentence that names a VPN in an instruction file, in English and French. An order or an obligation sets the VPN check to on, and [the setting of the user](#vpn-setting-of-the-live-discussion) overrides this sentence. No VPN order holds a request. A condition that names a work limits the check to this work: `Connect the VPN before each download from the supplier` concerns a request whose `research_scope` shares a word with the condition, such as `supplier catalogue`. A condition on web access, a search, research or external work concerns each request with a `research_scope`. A condition on a state, a time, a place, a person or a reason, as in `Connect the VPN when you are not on site`, concerns each of them too, because the launcher cannot check it. The same holds for a condition that names no separate work, as in `for our company`, `before any command` or `for all traffic`, and for a noun that the parser does not know. The condition of a second order, as in `The VPN is mandatory, and before a release tell the owner`, limits no VPN order. The field `applies` in `restrictions` states which requests the order concerns. An order without a condition and `require_vpn` in a policy file stay complete beside a conditional order. The row of a conditional order in `restrictions` gives `condition`, `applies` and `text`. An order that the setting of the user overrides has the field `overridden`. A negation of the VPN, a free choice, an order to end the connection, a heading or a description sets none. The parser decides no other sentence, such as one in another language: this sentence sets none, and `restrictions` lists it with the rule `vpn_sentence`, the state `not decided`, its text and its file.

```json
{"require_vpn":true,"deny_llm":false,"require_harness":true,"locations":["local","host"]}
```

### VPN setting of the live discussion

The user sets the VPN once, in the live discussion before the launch of processes. The setting belongs to the project, and each session and each process that starts afterwards uses it. The first source of this list that states a value decides:

1. `require_vpn` in a policy file. The check stays on.
2. The setting of the user.
3. An order in `AGENTS.md` of the project or of a folder above it.
4. The default: off.

The user has three ways. With an attached prompt hook, each one takes effect from the prompt:

- A sentence: `Connect the VPN before web access` sets the check to on, and `Work without the VPN` sets it to off.
- A confirmation: `I am on the VPN`, or `eng_sk confirm-vpn` in the terminal. One confirmation holds for the project until the next switch.
- A command: `/eng_sk_vpn on`, `/eng_sk_vpn off`, `VPN CHECK ON` or `VPN CHECK OFF`, in the prompt or in the terminal.

The hook reads complete sentences in English and French, and its reply names the setting that it stored. `off` and a confirmation need a complete statement on the VPN of the user, such as `No VPN needed`, because each of them ends a check or an open question. Quoted text, code, a question, a doubt (`I am probably on the VPN`), a description (`The old design had no VPN`), a text to write (`Change the text to VPN is not needed`) and a VPN as the object of the work set nothing. The reply names a doubt on the connection and an order that the hook cannot give to the user, such as `The remote operators must use the VPN`, as a sentence that sets no value. The hook compares a statement with the sentence after it only: `The VPN is running. Review its firewall load.` sets nothing. When an order is on and nobody confirmed it, the first prompt gives its source and its condition once. A changed order gets one more sentence. `/eng_sk_hook off` gives no such sentence, and the hook then reads the commands only.

No process asks about the VPN, waits for it or refuses a request because of it. Each model attempt records the setting in `vpn`: `off`, `on, confirmed` or `on, not confirmed`. A change of the setting during a request holds nothing. An order of the user that forbids web work keeps its complete effect.

### Command families

Use `eng_sk menu` to read command examples, preview changes and confirm in the trusted local terminal. Use `eng_sk /eng_sk_help FAMILY` for one family. Use `eng_sk /eng_sk_status` for project settings. In a bound project without the program `eng_sk`, `scripts/eng_sk.py /eng_sk_status` through `.engineering-skills/run.py` gives the same reply. Each restriction gives the `path` of its source. `prompt_hook` gives the mode only for a registered hook, `not registered` for a detached one, and `UNKNOWN (configured: MODE)` in the other case. The local handler makes zero model requests. A client can spend a chat turn on an attachment, free-text planning or an unhandled prompt.

| Terminal command after `eng_sk` | Action |
|---|---|
| `/eng_sk_harness status` | Turn the harness on or off, or show status. |
| `/eng_sk_llm status` | Set model permission, stop requests, or restrict location. `stop` keeps the saved permission. `any` removes the location preference. |
| `/eng_sk_vpn status` | Set or show the VPN check of the project. |
| `/eng_sk_classifier status` | Turn the local request classifier on or off, or show status. |
| `/eng_sk_vectors status` | Turn vector search on or off, select model or size, or show status. |
| `/eng_sk_providers` | List, add, update, remove, enable, or disable model providers. |
| `/eng_sk_services` | List, add, update, remove, enable, or disable model services. |
| `/eng_sk_models` | List, add, update, remove, enable, or disable model deployments. |
| `/eng_sk_refresh` | Recalculate the route eligibility from the registry. The command contacts no service. |
| `/eng_sk_routing` | Show model route eligibility and exclusions. |
| `/eng_sk_usage` | Show recorded model usage. |
| `/eng_sk_plan CASE.json` | Compare local engineering procedure routes. |
| `/eng_sk_help` | Show command families and terminal examples. |
| `/eng_sk_status` | Show project control settings and observations. |
| `/eng_sk_skills list` | List and inspect skills, or change skill preferences. |
| `/eng_sk_mcp list` | List and inspect MCP servers, or change permissions. |
| `/eng_sk_hook status` | Inspect hook settings or preview hook attachment. |
| `/eng_sk_knowledge gaps` | [Diagnose missing evidence and control acquisition](memory-and-knowledge.md). |
| `/eng_sk_memory stats` and `/eng_sk_memory report` | [Check collection, retrieval and use](memory-and-knowledge.md). |
| `/eng_sk_dreamon status` | [Improve an area with DreamOn](#improve-an-area-with-dreamon): the engine, the project, the memory or the knowledge bases. |

Two operator commands measure and count. `eng_sk benchmark` runs the [benchmark](../benchmarks/README.md) offline and writes its report below `_local/benchmarks/`. `eng_sk kb-stats` reads the knowledge bases and writes their [statistics](kb-stats.md). Both have their own `--help` and start no model request. `eng_sk benchmark --levels` is the exception: it compares a named model [with and without the skills](../benchmarks/README.md#compare-a-model-with-and-without-the-skills) and makes model calls on the account of the user.

Use `eng_sk --session ID /eng_sk_harness status` for an explicit session. Project changes clear matching session overrides. Mandatory skill, hook and MCP rules can be stored in project `.engineering-skills/component-policy.json` or the system component policy. For example, `{"components":{"mcp":{"engineering-knowledge":false}}}` blocks the knowledge transport. Local evidence retrieval uses its own skill permissions.

The prompt hook previews writes, including exact submitted lines. The VPN setting is the exception: it takes effect from the prompt. Use the trusted terminal for each other effect. A host that gives a model unrestricted access to the terminal or project state can bypass the operator boundary. Keep the operator terminal outside model execution.

### Contract of each operation

`eng_sk contract` gives one row for each operation. `eng_sk contract NAME` gives one row. The command reads files of the package only. It needs no journal, and it works with the harness off. The rows stand in `contracts/engineering-commands.json`, and the terminal, the action service and a Python program follow them.

The terminal contract reply and action service initialization identify the loaded package, command schema digest and version, encoding and binding state. A registered effect uses the contract the service loaded. The binding label `contract_pinned` verifies the loaded command schema against the project binding. A contract change or replacement of that binding stops further effects through the existing action service. Independent reads remain available with their loaded contract. A compatible legacy host can initialize using its supported protocol version.

| Field | Content |
|---|---|
| `effect` | `read` changes no record and no setting. `write` changes one. `run` starts a procedure, a model request or another program. |
| `authorization` | The permission that the operation needs. |
| `inputs`, `one_of` | Each input with its type, choices and default. `found_by` names the operations that find this value from a goal. `one_of` lists the groups of inputs, and a call gives one complete group. `one_of_reason` holds the refusal when the row states its own text. |
| `reply` | `fields` lists the fields of each successful reply, and `varies` states the others. |
| `refusals` | The refusals of the operation. A policy, a component or a stage can refuse too, with its own reason. |
| `reads` | The services and records that the operation opens. |
| `interfaces` | For `terminal`, `action_service` and `library`: `offered`, the accepted `inputs`, and `reason` when the interface does not offer the operation. `without` gives the reason for each input that the interface does not accept. |
| `absent` | The fields that the row does not state. An absent field stops no call. |

The same request has three forms and one reply:

```sh
eng_sk status REQUEST_ID
```

```json
{"name": "eng_sk_status", "arguments": {"request_id": "REQUEST_ID"}}
```

```python
from harness import interface
from harness.state import Store

store = Store(PROJECT)
reply = interface.call(store, "status", {"request_id": "REQUEST_ID"})
stopped = interface.failed("status", reply)
```

`interface.failed` is true for a reply without a usable result. The terminal then gives exit code 1, and the action service gives `isError: true`. A reply of an operation `procedure.*` gives exit code 0 and `interface.failed` false, also when it shows a request with the status `BLOCKED`. A refusal gives exit code 2, an error of the service, or `ValueError`, with the same reason. A tool can state its own `effect`, `summary` and `authorization` in `interfaces.action_service`. The JSON object of standard input is the input `data`. `execute` takes `operation` with `data`, or `request_id` of a prepared request. The library runs in the process of the caller. It isolates nothing and gives no permission that the terminal does not give: an owner decision with the field `action` needs the interactive terminal.

An exact call needs no search. A caller that knows the goal only searches first:

| First call | Services that it opens |
|---|---|
| `execute` with the exact operation, conditions and input | Journal, policy, active procedure and route text. The evidence of the procedure needs one search of the configured knowledge bases. |
| `procedure.find` with a goal | Journal and capability registry |
| `recall` with the source `procedures` | Journal and capability registry |
| `recall` with the source `tasks` | Journal |
| `recall` with the source `documents` or `helpers` | Journal, project files and the stored words of these files |
| `recall` with the source `knowledge` | Knowledge bases |

The action service gives both searches as tools that only read. `eng_sk_recall` takes the inputs of `recall`. `eng_sk_procedure_find` takes the inputs of `procedure.find` and stores no search: `search` is `null` for a goal without a stored search. `next` of both tools names the tool and the cursor. Other fields can name a terminal command. The terminal command stores the search. A recall of documents or helpers fills the stored words below the cache folder of the user. A recall of helpers with a text also gives `reuse`: the instruction on the use of a found function and the `call` of the search. It appends one line to `_local/tools/searches.jsonl` with `call`, `at`, `session`, `question`, `functions` (each shown helper as `FILE#LINE`) and `total`. Without the folder `_local/tools/`, or when the file takes no line, `call` is `null` and the search goes on. Rate the function that you used with this `call`. No match gives a permission.

Find the operation with `procedure.find` or with the recall of procedures, then make the exact call. No first call needs the source `knowledge` to find an operation.

`uv run --offline --no-sync python -B benchmarks/host_interface.py` in the source checkout runs the same requests on the three interfaces with invented procedures.

### Engineering Skills plugin mention

Select `@engineering-skills` or `[@engineering-skills](plugin://engineering-skills@engineering-local-branch)` in a project whose instructions include the mention protocol. A bare mention requests the family menu. Add `/eng_sk_help llm` for one family or `/eng_sk_status` for the project summary. The status reply distinguishes saved preferences, effective settings and previews. It names the policy file that keeps the VPN check on.

The mention supplies command guidance for other actions. Use `eng_sk menu` in the trusted project terminal to review and confirm changes. When the client cannot read the terminal, the mention can show the command families and report `LOCAL STATE UNKNOWN`.

### Project discovery and recovery

Pi lists the command guidance skills under names such as `eng-sk-help` (`/skill:eng-sk-help`). The Engineering Skills control command remains `/eng_sk_help`, and its terminal form remains `eng_sk /eng_sk_help`. Use `/reload` in Pi after updating the skill files. If Pi still warns about underscores, check the `SKILL.md` path in the warning for an older installed copy.

For a project with an existing code-only binding, stage the reviewed Codex project layout from the Engineering Skills checkout.

```sh
uv run --offline --no-sync --no-cache python -B installers/multiclient/adapter/project_upgrade.py stage --project PROJECT --runtime "$PWD" --stage-dir NEW_STAGE --command-skills
uv run --offline --no-sync --no-cache python -B installers/multiclient/adapter/project_upgrade.py apply --stage-dir NEW_STAGE --approval PLAN_ID
```

The plan lists added command skills and any conflicting names. Reload the client and record picker and slash results independently. Use `rollback` with the same stage and approval to restore the prior binding. Use a reviewed upgrade with `--no-command-skills` before selecting the separate native plugin layout.

`/eng_sk_hook off` leaves exact controls available and stops prompt routing. `/eng_sk_hook detach` and `/eng_sk_hook attach` preview removal and restoration of the owned project host handler. Apply host previews in `eng_sk menu`. Use `rollback APPROVAL` in the same menu to restore a host setting from its receipt, then reload Codex. The project terminal remains available for harness recovery and job cancellation.

`/eng_sk_hook session status` reports the configured owner, effective permission, registration, host trust, expected router digest and recovery instruction. `/eng_sk_hook session on` and `off` control router injection for either the plugin-owned or project-owned SessionStart hook. `/eng_sk_hook session attach` and `detach` preview changes only to the project-owned hook; confirm the displayed plan in the trusted project terminal. The project-owned hook is the preferred route for the current Engineering Skills installation.

### Claude Code hook events

The hook command `eng_sk hook` reads one Claude Code payload from standard input.

| Event | Reply of the hook command |
|---|---|
| `UserPromptSubmit` | Routing context and writer instructions for a request. `{}` for a greeting alone. A block for a control, such as an unknown `/eng_sk_` command. |
| `PostToolUse`, `PostToolUseFailure`, `Stop` | `{}`. With capture on, the command records the event. A `Stop` reply holds no `decision`, so it starts no further work. |
| `SubagentStart` | `hookSpecificOutput.additionalContext` of less than 1200 bytes before the line `Project log:`: the entry skill `engineering-router`, the knowledge tools `search_kbs`, `find_rules` and `get`, the priority of the task of the caller, the rule to try another way, and the statement that the text gives no permission. With an active project log, the line `Project log:` adds the command for one entry. `SessionStart` gives the same line. A project needs no binding. |

`SubagentStart` gives no output when `/eng_sk_harness off`, `/eng_sk_hook off`, `/eng_sk_hook session off` or a disabled `engineering-router` skill applies.

The host must register an event before it calls the command. `/eng_sk_hook status` shows the registered events.

A failure of the hook command ends with exit code `0`. Examples are a damaged payload, a damaged binding, a damaged policy and an unreadable journal. Claude Code then continues the prompt, the tool and the stop. For `UserPromptSubmit` the reply can hold `systemMessage` with the reason. When the failure affects only the route of a request, the context names the reason or gives the route with `mode: blocked`. The launcher `installers/native/launch.py` runs before the hook command. For a binding that it cannot use, such as a binding file without its runner `run.py`, the launcher also ends a hook call with exit code `0`, and a `UserPromptSubmit` reply holds `systemMessage`. The hook command of the Claude plugin ends with `|| exit 1`. A failure of the command before the launcher starts, such as an absent program, ends with exit code `1`, so Claude Code reports it and blocks nothing.

A project can be bound to a runtime that predates the event `SubagentStart`. For this event the launcher answers from its own package, and the other events run in the bound runtime. The bound runtime gives the other hook replies of this section after an upgrade. The upgrade is one step for each bound project.

`/eng_sk_hook status` and `/eng_sk_hook session status` add the field `claude_code` to the entry. The command reads these files and writes none of them:

- `settings.json` in the Claude Code folder (`CLAUDE_CONFIG_DIR`, default `~/.claude`), and `.claude/settings.json` and `.claude/settings.local.json` of the project.
- `plugins/installed_plugins.json` in the Claude Code folder.
- `hooks/hooks.json` of each enabled and installed `engineering-skills` plugin.

`claude_code` holds `registration` (`registered`, `not registered`, `disabled by disableAllHooks` or `UNKNOWN`). The value is for one event: `UserPromptSubmit` for `/eng_sk_hook status`, and `SessionStart` for `/eng_sk_hook session status`. `claude_code` also holds `events`, which lists each registered event, and `sources` with the file, the events, the plugin and its version. `unread` names each file that the command cannot read. `host_delivery` is `UNKNOWN`: a registration does not show that Claude Code called the hook. The fields `registration` and `configured_owner` of the entry describe the Codex registration.

### Command hook

`harness/command_hook.py` reads each shell command of an agent before it runs. `harness/command_rules.json` holds the rules. They apply to the work in the checkout that holds the program. The installed Claude Code plugin and the Pi extension start the program.

| Rule | Commands | Reply |
|---|---|---|
| `push` | `git push` | Stop |
| `sudo` | `sudo` | Stop |
| `delete-db` | A deletion, a move or an overwrite of a database file below `kb/` or `_local/`, or of `_local/project-log`: `rm`, `unlink`, `shred`, `truncate`, `mv`, `cp`, `tee`, `>`, `git rm`, `git mv`, and `git clean` with `-x` or `-X` | Stop |
| `pip` | `pip install`, `python -m pip install` | Warning |
| `add-all` | `git add -A`, `git add .`, `git commit -a` | Warning |
| `discard` | `git reset --hard`, `git checkout -- PATH`, `git restore PATH`, `git clean -f`, `git stash` | Warning |
| `branch` | `git worktree add`, `git checkout -b`, `git switch -c` | Warning |
| `skip-hooks` | `git revert`, `git cherry-pick`, `git am`, `git rebase`, `git pull --rebase`, `git pull -r`, `git commit --no-verify`, `git commit -n`, `git merge --no-verify`, `git pull --no-verify`, `git -c core.hooksPath=...` | Warning |

- **Warning.** The command runs. The agent gets the text one time for each rule and session. The text names the safe way.
- **First stop.** The command does not run. The text tells the agent to go on with the other work.
- **Second try.** The client program asks the owner. A subagent, a client without a question and a run without a terminal get one text in place of the question: go on with the other work, and name the command in the report.
- **Fault.** The command runs. One check ends after 3 seconds, and the command runs.

`skip-hooks` names the commands that skip the Git hook `pre-commit` or `commit-msg`, so an agent can [change the marked text of a person](architecture/agent-guide.md#mark-the-text-of-a-person) without a notice. The agent then reads `git show --stat` of each new commit. `--abort`, `--quit`, `revert` and `cherry-pick` with `--continue` or `--no-commit` give no warning.

`add-all`, `discard`, `branch` and `skip-hooks` apply when Git works on the checkout itself. A copy with its own `.git` gives no warning. The hook reads the folder from `cd`, `git -C` and the variables of the command.

The hook finds mistakes. It is no security barrier. It does not read `bash -c "..."`, `"$(...)"` between double quotes, `find -delete`, a script, a loop variable or a command of `ssh`.

The owner turns the hook off with the empty file `command-hook/off` in the state folder of the project (`ENGINEERING_SKILLS_STATE`, default `_local/state`), and on again without this file. The same folder holds one empty file for each message that an agent got.

Pi has no field for a warning before a command, so the warning stands at the end of the result of the command. Pi asks the owner when it has a user interface.

The installer writes no file of Crush. This entry of `crush.json` starts the hook, with the path of the checkout in place of `CHECKOUT`. The documentation of Crush 0.73.0 gives the format. No run with Crush checked it:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "^bash$",
        "command": "CHECKOUT/.venv/bin/python3 -I -S CHECKOUT/harness/command_hook.py crush CHECKOUT || exit 0",
        "timeout": 5
      }
    ]
  }
}
```

### Suggestions for other requests

The prompt hook reads the complete active text of a request that no route pattern matches (`harness/requests.py`). The legacy `suggest(text, limit)` call retains its explicit limit and reports `characters_read` and `characters_total` when it cuts text. The hook can name a question type (`cause`, `design` or `value`) and multiple possible disciplines. The classifier reads the prompt after client-block removal in batches before the word rules; the [classifier guide](request-classification.md) states the cache, coverage and continuation limits. The suggestion selects no profile and no mode, grants no permission and blocks nothing. A request without technical words gets no suggestion. `/eng_sk_hook off` removes the suggestions.

Measured once on 260 prompts that the author of the words had not read: 75 of 84 suggested disciplines fit, 78 of 120 requests with a discipline got it, 75 of 80 stated question types fit, and 63 of 68 ordinary prompts got no suggestion. The prompts are invented.

The hook recognizes common stop orders in both languages, for example `stop everything` and `Arrête la migration`. It recognized 6 of 60 stop orders in free wording and gave 0 false stops on 60 other prompts. The hook is no stop control: the engineer who reads the request follows each stop order. A prompt with several stop orders gives each target in `subjects`. The verbs terminate, suspend, interrupt and discontinue give a stop order only for a run, a task or an action of the assistant: `Terminate the training` is a stop order, and `Suspend the beam from two cables` and `Terminate the pipe run at the wall` are none. For a request in another language, the hook states that the stop patterns read English and French.

A prompt that continues work, such as `continue`, gets a route only when the host sends a `task_context`. A context that is incomplete or that differs blocks the prompt. Without a context, the prompt goes on like each other request. A stop order beside a continuation keeps its route, and `constraints` holds the continuation.

A French review request, such as `Vérifie le jeu du roulement sur le plan`, gets the route of the same English request.

A text that starts with the words of a control, such as `Engineering status report`, is no control. The hook blocks only a control in upper case or a control with one mistyped word. For a text with one other word, the context names the family and `/eng_sk_help`.

### Read the instructions for the kind of work

The hook reads the kind of work and the permissions from the English and French words of the request. A route holds them in the field `work`. A request without a route gets the line `Work instructions:` with one JSON object. A line `Restrictions of the request:` stands before it for each restriction that no permission holds, such as `Do not search the web`, in each position of the prompt. When the list needs more than the size of the reply, the line gives their count. The request must name an engineering subject or a recorded object, or ask for a review of a named object: `Review the shim. Do not edit files.` gets the instructions of a review and the refused edit. The line selects no route. Ordinary conversation, such as `Check the train times.`, a review without an object, such as `Review it.`, and a restriction alone get no such line. `eng_sk recall` gives the same field in `context.work`.

- `kinds`: `measurement`, `investigation`, `review`, `writing` and `execution`, in the order of the request. `Review the measurement report` is a review. `Review the parser, then fix it` gives `review` and `execution`.
- `permissions`: `cancellation`, `advice`, `audit`, `edit` and `memory`. Each one has its own `state`: `requested`, `refused`, `limited` (one part is requested and one part is refused) or `not_stated`. `requested` and `refused` hold the words of the request. One permission never sets another one: a review with proposals gives no permission to edit, and a permission to edit gives no permission to keep a fact in memory.
- `obligations`: one row for each instruction, with `id`, the condition in `applies` and `text`. A route gives the same IDs in `obligation_ids`.
- `authority`: always `NONE`. This field describes non-authorizing metadata; it neither grants permission nor automatically denies an action. A prepared request field, retrieved record, match or tool reply grants no authority. The current owner's instruction in the trusted host context can authorize an action within its exact scope. The launcher still checks the owner's exact authorization and its existing controls before each effect.

The hook shows only the stated permissions. When the texts do not fit within the host reply capacity, the hook first removes the texts of the general obligations, then the copied words of the request, then the texts of the conditions. It keeps the kinds, the states and the IDs. An owner rule, a conflict, an exclusion of an earlier task and one reference of each named object come before the texts. `more` then gives the `eng_sk recall` command for the texts. A route always gives each ID in `obligation_ids`. In a reply without a route, the IDs give way only to an owner rule, a conflict or the recall command; `obligation_total` then gives their number.

An explicit request to execute a physical modeling increment or create a physical model names an edit; the actual permission still belongs to the owner, and named exclusions continue to apply. Each item of a list is a part of the request. The words decide, not the meaning. A request with other words gets no kind, and `gaps` of `eng_sk recall` states this. Read the request itself.

### Read operation and worker return versions

Use `eng_sk contract OPERATION` to inspect the available interfaces, inputs, effect and refusal conditions. When the contract advertises explicit versions, select a supported version and verify the version and encoding in the result. Unversioned callers use the documented legacy contract. See the [vocabulary reference](terminology.md) for stable concept identities and supported languages.

A delegation assignment advertises `return_protocol`. A worker that supports the listed JSON version can echo it in `return_version`. A worker on the legacy contract omits that field. The checker rejects an explicit version that the assignment did not advertise. A successful check establishes the return contract and its evidence obligations.

### Follow compact prompt routes

For a request such as “Review software architecture. Check bearing clearance on the drawing.” the hook returns a separate owner, skills and evidence obligation in each `goal_routes` entry. Read all entries, including any blocked decision. The first usable route supplies the top-level guidance. Retain the shared constraints and review any `unrouted_goals` separately. A programming tool alone does not assign a physical decision to software engineering. A new subject in a continuation requires its own context.

The full version 2 advisory view gives `task_id`, stable `goal_id`, `revision`, `parent_revision`, original UTF-8 byte `source_spans`, `object_ref`, outcome, duties, restrictions, conditions and evidence. Reordering independent clauses keeps each goal's identity and revision. A changed restriction gives the affected scope a new revision. A named planning subject keeps its own discipline. Wording such as “only after commissioning approval” states a prerequisite and does not authorize an effect. An independent status request remains read-only beside an engineering request. Optional evidence ordering uses ordinal activity strengths after eligible coverage. It preserves required duties and restrictions. The full view records the order before and after the activity strength applies.

After a multi-goal request, a short question such as “Is the plan ready for execution?” can reach the live hook without a discipline route. The hook recognizes a single question about a version such as `0.6.024`, a filename such as `foo.py`, or a recommendation such as “Should we change the database?” Asking for advice authorizes no change. An explicit action such as “Can you fix the problem?” follows the normal work and permission checks. For a recognized question with no new work request, the hook reads current session advice and asks the assistant to answer directly. It includes goal IDs only when one advisory task matches. It leaves the original advice unchanged. If the advice expires or several tasks match, check the original assignment before continuing. A prior goal ID alone gives no authority to resume a job.

For a change such as “Change only the implementation plan to include migration”, the live hook treats the request as writing. The `work.plan_amendment` field identifies the revised plan when one current advisory task has exactly one planning goal. The hook keeps the goal IDs and sibling revisions, changes the plan and task revisions and retains the amendment byte span and digest. An immediate repeat leaves the revisions unchanged. A stored reference to the old plan no longer passes the owner transition check. A separate action such as “Fix the parser” still requires its own authority check.

When the field reads `UNLINKED`, check the original task and goal before applying a change. Several current tasks, expired advice or unavailable storage can prevent a match. If the context cannot fit, check the current advice before retrying. The hook never runs the plan.

Advice carries no execution authority. The ordinary live hook keeps the latest identity, activity, amendment span and object digests in owner-private volatile storage, without storing prompt text in that record. For an explicitly authorized transition, use interactive `eng_sk decide` with action `goal`. Supply the executable goal's exact `object_ref` and an `advisory_ref` with `task_id`, `goal_id`, `revision` and matching `object_ref`. The existing goal instruction, targets, checks and permitted operations still apply. The owner sees these scope fields before confirming. A changed revision, missing volatile record or different session blocks the linked transition. The advice remains readable. Use owner action `goal_advice_withdraw` with `event_id` and the exact `advisory_ref` to withhold one current advisory revision. Other advice and earlier approved goal records keep their own scopes.

A request to compare a modular monolith with microservices, propose a software architecture and plan its implementation or give an implementation plan gives three goals under the software engineer profile. The hook assigns each goal an ID within the task revision. `after` preserves the order of the requested results. `depends_on` names a prerequisite when the wording identifies one. The plan is a proposal and the route's `work.authority` remains `NONE`. `goal_evidence` lists each reference once and gives its applicability separately for every goal that matched it. A match does not establish that the consumer used the reference. If a necessary part does not fit, use the [scoped continuation](#find-earlier-work-by-its-object) before acting on that part. Independent permitted reads remain available.

When a host supplies no byte or reference envelope, the hook uses the shape of the request to select a first response. A compound route includes every goal identity and its applicable restrictions. The response includes counts and scoped continuations for deferred detail. If the private continuation store is unavailable, the response keeps the available rules, goal summaries and earlier-work references and reports the unavailable exact lookup. When a continuation holds optional earlier work, the first response keeps the known rules, conflicts and exclusions. The first response keeps the identities and available reasons of unrouted goals even when exact expansion is unavailable. An explicit host envelope still controls the delivered bytes and references.

Pi records the UTF-8 bytes and digest of the received hook context separately from the whole provider request. Its selection receipt shows that the adapter selected that context for delivery. Worker cancellation and model use need their own observations.

When one route exceeds the host context budget, the hook can return the obligation IDs, the route reason and an exact continuation. Read that continuation before an affected action. The full route command supplies route procedure guidance. It does not substitute for the captured interpretation. Earlier-work rows can take the place of skill sections that the exact continuation can reopen.

The prompt hook publishes `message_access` with `status` and, when space permits, original character spans and the visible text length. When `status` equals `available`, its `expand` command retrieves the scoped version 1 `message_interpretation` through `eng_sk recall`. That JSON stores the original user text once, parts and intents, word and classifier scores, activity basis, permission classes, checked task and plan references, coverage and response requirements. The visible route keeps private prompt text out of the reply. A client block supplies no user order. The full interpretation's source spans refer to the original submitted prompt. The hook keeps a route with its work command and recall continuation when the host context limit hides detail. The hook's fallback for an unavailable route section also publishes `message_access`.

For routed and unmatched requests, `classification.word_discipline_matches` stores each eligible normalized strong and weak keyword match before the discipline scorer filters or ranks it. The hook can offer private continuation when the matches produce no visible suggestion. Only an authorized owner-scoped continuation exposes the inventory. If private storage or publication fails, the hook reports `unavailable`, omits the continuation handle and preserves available advice and writer instructions within the host limit. If the owner refuses storage, the hook reports `refused` and omits the handle. Resubmit the same eligible request with current permission to regenerate the inventory. If the original request is unavailable, the keyword evidence for it is unavailable. See [discipline keyword matches](request-classification.md#retain-discipline-keyword-matches).

For a standalone execution-status request or a task table within another answer, the writer uses the hook's `execution_status` duty and reporting period. The current session supplies the default period. The writer reconciles execution records with an independent, verified task inventory and delivers one checked table. Missing state evidence yields `UNKNOWN` for the affected task. An unverified inventory makes task coverage unknown. Restore the current inventory or the affected receipt, then run the [execution-status check](reporting.md#report-execution-status) again. Preserve supported rows and any independent explanation.

A command alias keeps the original prefix position in the internal hook event for the command caller. The alias and its direct control return the same public command result.

A request to list existing capabilities receives a source-location instruction without starting a capability. A physical-model status request receives a preservation instruction. A request to explain a reason while other agents run receives answer-order and preservation instructions. A question with a separate restriction keeps that restriction beside a valid advisory goal; an expired advisory reference leaves the goal unresolved while the question remains answerable. The hook starts no task for ordinary chat.

A standalone greeting or acknowledgment produces no writer guidance. A damaged journal can still leave an independent question answerable from the current request. The fallback identifies the delivery gap and keeps the available question and restrictions.

For example, “EXECUTE the IFC reconstruction correction” requests an authority check and the applicable procedure sections. Check the actual permission before editing. Carry the procedure's exclusions into the model inputs. A source may establish a profile while leaving its dimensions unknown. Use current project evidence to resolve the missing values and continue independent work. The hook supplies guidance and scoped references. Direct modeling scripts still own their input checks and failure records.

The public `eng_sk route ROLE --mode MODE` command keeps full output as its default. Use `--detail compact` when a caller needs operation-specific context references. A compact route gives the selected operation, mode, owner, skill IDs, mandatory obligation IDs, package version, digest, and section references. Each section reference gives a skill ID, section, package revision, source path, byte bounds, and SHA-256. Resolve one requested section with `uv run --offline --no-sync python -B .engineering-skills/run.py scripts/package.py resolve-section SKILL_ID SECTION --sha256 DIGEST`. The resolver returns text only after it verifies the section digest against the package section map and current source bytes.

The hook gives earlier work on the object that the request names. It reads the project journal for the modes `discussion`, `local-retrieval`, `planning` and `authority-check`, and for a request without a route. A request without a route receives the text `Earlier work:` with one JSON object. These fields hold the result:

- `recall`: the references that fit in the reply. Each one gives `reference`, `eligibility`, `reason`, `memory` (the [memory role](#read-the-context-of-a-request)), `match` (why the record matches) and `task` (the request ID) when it differs from the reference ID. Project decision rules come first, then the receipt conflicts of the related tasks, then one reference of each named object, then one failure of each different cause, then one reference of each other task. The cause with the fewest [runs](#read-the-context-of-a-request) comes first. A conflict row gives `differing_fields`. A failure row gives `cause`; the hook cuts a cause after 300 characters and marks the cut with `...`. The row that stands for a cause also gives `runs` and `attempts`. The row for the attempts without a recorded cause has no `cause` and gives their `failure_codes`. A task with two causes can give two rows with one reference.
- `exclusions`: the exclusions that the earlier tasks recorded. They come after the rules and the conflicts and before the other references. `recall_exclusions_omitted` gives the number of exclusions that do not fit or that hold a path or a protected word; `recall_next` reaches the first group and names the task of the second group.
- `recall_causes_omitted`: the number of different causes that do not fit.
- `counterexamples`: the reasons of the [counterexamples](#read-the-context-of-a-request) that fit after the causes. `counterexamples_omitted` gives the number of the others.
- `other_sessions_next`: the command for the work of each other session, when it fits.
- `recall_total`: the number of all references.
- `recall_next`: the complete [`eng_sk recall`](#find-earlier-work-by-its-object) command that reaches every reference. The field is absent when the reply holds every reference, every exclusion and every counterexample.

When no short text finds the same objects, the command is `eng_sk recall -`. The field `recall_input` then says what to supply: the complete text of the request on standard input.

The `Earlier work:` marker can follow the writer instructions on the same line. Read the JSON object after the marker. When the final reply has room for fewer earlier-work rows, the hook updates the omission counts and retains the recall command. Count decision rules and conflicts separately against their respective totals.

When the project decision rules do not all fit, `recall_rules_omitted` gives the number of missing rules. `recall_conflicts_omitted` gives the number of missing conflicts. Run `recall_next` before the work continues: its first references are the rules and the conflicts. A rule with no named object starts no recall. The hook searches the project journal only; [`--source`](#search-the-other-sources-of-the-project) searches the documents, scripts and knowledge collections. `recall_diagnostics` names records that the hook cannot read, and `recall_diagnostics_omitted` gives the number of the diagnostics that do not fit. When the total and the command do not fit beside the route of a long request, the hook shortens the copy of the request in `subject` and marks the cut with `...`. When they still do not fit, the hook returns the full-route fallback.

The active `UserPromptSubmit` route uses the host’s `context_bytes` and `references` values for the first reply. It counts UTF-8 bytes including the final newline. Without a host limit the route can return the full context. The route puts obligation IDs before optional guidance. When the compact index, reference count, or response-size limit prevents compact context, the route returns a reason and full-route fallback when the envelope can carry them. A bounded route reports how many skill references it omits in `skill_references_omitted`. When a required skill is disabled, the hook returns the route with `mode: blocked` in the context, and `cause` names the skill. When the skill `engineering-router` is disabled, the hook returns `{}`. A source verification failure or an absent compact index also gives a route with `mode: blocked`. In each case the hook blocks no prompt, and unrelated exact controls stay available. A blocked route blocks the operation that depends on it. Follow the stated fallback under current policy, and do not treat the reply as permission to use unverified content.

The compact route verifies each referenced source file against its digest before returning section references. It scans each source with a reusable 65,536-byte buffer. When the route already verifies the writer's Communication review section, the writer projection uses the same reference. A section reader verifies its own source before returning section bytes.

Keep the complete applicable project `AGENTS.md` read. The full verified Router delivered at each eligible `SessionStart` lifecycle event stays outside the compact prompt limit. Each receiving context loads every body required by current policy, including after resume, fork, compaction of the client context, version change, and delegation. Pass source references and mandatory obligation IDs to a delegate; the receiving context resolves its own required sections.

The adapters do not return a receipt that proves a recipient saw a rendered body. Do not treat prompt text, `task_context`, a digest string, or a prior hook response as delivery evidence. A renderer can deduplicate controlled text only within one render and only when its in-memory ledger records text that renderer appended to that output. Start every later render with an empty ledger. When a hook is unavailable or untrusted, do not use its route; run the full route through the trusted project CLI or read the full installed/bound skill files, then bypass compact deduplication. The host must still enforce trust and permissions.

The Codex CLI `0.179.0` local verification observed zero router-body injections from untrusted project and plugin handlers. Trusted host delivery and desktop delivery are `UNKNOWN`. A direct adapter check does not establish host delivery. Open Codex `/hooks`, inspect and trust the exact definition, and review it again after its hash changes. Start a fresh CLI session after registration or trust changes. Restart Codex desktop after local plugin files change. Record delivery only when a model request contains the router text and expected digest. The local handler reads the router and returns context without making a model request; the router text consumes context tokens. If verified context is absent, load Engineering Router manually or include it in the first task prompt.

See [ChatGPT command guidance](chatgpt-controls.md) for portable command entries and the manual terminal handoff.

## Stage and recover an installed CAD reader

Use `eng_sk stage-cad cad-projection --manifest PATH` or `eng_sk stage-cad cad-purpose --manifest PATH` with the reviewed installed package manifest. The command checks descriptor and dependency hashes and returns a revision and case receipts for review. Activate the revision separately. Use the project reader for an operation that returns `PROJECT_RUNNER_REQUIRED`. For discovery, a blocked CAD job can supply `input.procedure_discovery.catalogue` and `input.procedure_discovery.manifest` as project-relative paths. Project catalogue coverage remains separate from the active registry and the installed reader.

Use `eng_sk rollback OPERATION --to-inactive --previous CURRENT --reviewer REVIEWER` for a first activation. The journal drops the active pointer and retains procedure history and prior results. For a replacement, provide its actual predecessor revision instead of `--to-inactive`. The current digest and independent reviewer are required for both commands.

Execute or resume a prepared request through the action service with optional `response_mode: compact`. Use `eng_sk_summary` or `eng_sk summary REQUEST_ID` to read the same compact result. Use `eng_sk_status` for the full record. It accepts `detail`, `since` and `reference`, as the terminal command does.

## Read task status and scoped recall

### Writer instructions and previous answers

The prompt hook supplies one ordered `responses` array inside `writer_instructions`. Single and multiple routes use the field in the routing JSON. Suggestions use the JSON after `Writer instructions:`. Each entry names its source parts and carries the available purpose, question or action, format, checks and evidence scope. For example, `we discuss point 2` keeps a discussion response about `point 2` when no discipline route applies. The writer checks the current conversation for the subject.

The hook keeps the full interpretation in the scoped continuation when storage permits. When routing, storage or delivery limits remove detail, the writer uses the original request and current project rules, answers independent questions, and pauses effects that need missing information. Follow an expansion only when it supplies the verified retrieval method and matching scope.

A results request keeps its purpose when the event supplies no task receipt. A task reference needs a matching current receipt or an exact task ID that the project can verify under the current actor, session and input revision. For execution status, the current session supplies the default period. A previous-answer file reference must match the current project, actor and session, the file SHA-256 and one Markdown table header. The writer can also identify the exact earlier answer in the current host conversation. Verify one target cell before making a cell correction. A missing table affects only its own correction. A reference grants no authority to edit or execute work.

### Expand a prompt interpretation

The hook response carries a projection of the interpretation. If the hook provides an expansion, use `eng_sk_recall` when its project and session match the hook. If the hook supplies a session and the MCP connection does not confirm the same project and session, use the project CLI with the project, session and arguments in the expansion. If neither caller has a session and both use the same project, use `eng_sk_recall` without a session. Choose the route before the call. An `UNAVAILABLE` result does not establish a session mismatch. Never retry a refusal through another scope. The top-level expansion enumerates the result. An inventory entry opens its group, and a goal entry opens its exact record. Use the same project and session. Complete dependent actions only after reading the instructions and restrictions that apply to them.

The terminal accepts the same continuation through `eng_sk --session SESSION recall --operation-version 1 --continuation HANDLE`. Omit `--session` for a hook with no session. Use `--group GROUP` or `--record RECORD` for a selected expansion. Keep the method, project, session and selection arguments for subsequent pages, and use the exact cursor from the producer's `next.arguments.after`. A large record can span several responses. Concatenate the decoded `base64-json-utf8` fragments in offset order, then parse the result as UTF-8 JSON. Expansion grants no permission and accepts no additional recall query or filter.

The `scoped-recall` capability advertises read version `1` and no write or dispatch versions. The terminal lists the capability, versions and required handle in `eng_sk recall --help`. The action service lists the same metadata and required arguments in `tools/list`. An explicit versioned result identifies `capability_id`, `operation_version` and `encoding`. A tool list that does not advertise version `1` cannot open this interpretation. Ordinary recall without `operation_version` keeps the legacy response format.

The continuation expires after 15 minutes. A new prompt supersedes it. The reader checks the local actor, project, session, task state and policy before returning a page. An unavailable continuation blocks only actions that need its missing interpretation. The hook uses owner-private volatile storage when available and returns `unavailable` for an overflow when it cannot retain the interpretation there. A capture opt-out does not cause the hook to retain a prompt in the journal. Ordinary scoped recall retains its existing interface.

### Associative Memory and Retrieval Module

The Associative Memory and Retrieval Module follows existing record links to return task-scoped candidate references, eligibility and evidence. The prompt route and preparation supply the current request scope and input revision. A status caller supplies the request ID and may select task detail or an exact projected reference. `recall_projection` returns relevant records. `stage_kb_impacts` and `affected_stages` trace changed knowledge evidence to dependent stages. Missing impact coverage marks dependent stages `UNKNOWN` and does not establish that unobserved stages are independent. A reference does not authorize an operation.

Preparation composes `functional_context` from explicit request conditions, request input and current applicable evidence linked by route source references or observations for the requested stage and its prerequisites. It follows directed evidence `source_refs` with record revisions and cycle detection. It excludes evidence for another explicit occurrence or interface, preserves functional conflicts and blocks the affected decision. It supplements only missing active contract conditions from agreeing evidence, then checks the exact condition set against the contract. Route and procedure conditions remain requirements; they do not establish facts about the current object. Planning uses evidence condition declarations as facts and procedure conditions as applicability requirements. Missing prerequisites remain unavailable. The composer does not infer a function from an object name or shape.

For example, `eng_sk status REQUEST_ID --detail task` reads the recorded source pins. If a changed source affects `derive-limit` and its successor `fit-decision`, task status can report both stages for reopening while leaving independent `appearance-check` available. The status view reports the affected stages and their recorded causes.

For a request with a `stage_ref`, the task view gives each stage of its route one time, in `impact` or in `unaffected`:

- `impact`: the affected stages, with `status`, `causes` and `predecessors`. `result` names the stored result that no longer serves: `request_id`, `result_digest` and `engineering_verdict`. `next` is `run` for a stage with an operation, `review` for a stage without one, `none` for a stage that the active route revision no longer holds, and `choose` when the project case differs from the case of the active route.
- `unaffected`: the other stages, with `reason`, `result` and `compared`, the names of the parts that the view compared, for example `input.load`, `evidence.loads`, `method`, `policy` and `route`. `reuse` is `retained` when an authorized request with equal input in a new route revision gets the stored result. It is `runs_again` when the procedure declares no `calculation`, wrote a project file, or has two results that differ. It is `no_result` when the stage has no result in this route revision and no stored result of an earlier revision serves. For a stage without a result in the active route revision, `retained` names the request of an earlier revision in `result`. An authorized request with equal input then gets this result.
- `impact_coverage`: `rerun` and `retained` list the stages in the order of the prerequisites. `rerun` also holds each stage with an operation that did not run yet. `information` is `INCOMPLETE` when `missing` names a source that the view cannot read, a stage that states no dependency, or a stage whose request has no final result. Read that request before you send a new one: `rerun` does not hold this stage. `route` gives the route revision of the request and the active one.

The view compares input versions, pinned files and knowledge records, authorizations, the active method, the project policy, the project case and the active route revision. For example, after a new version of the input `load`, `rerun` lists `load`, `strength` and `report`, and `retained` lists `finish`. A cause of a changed method gives `method_revision` and `observed_method`. A cause of a changed case gives the names in `case_fields`. A cause of a new route revision gives the changed parts of the stage in `parts`. The view starts no stage and grants no permission. A dependency that no record states stays unseen. The demonstration `uv run --offline --no-sync python -B benchmarks/change_impact.py` in the source checkout shows these cases with invented procedures.

A tolerance range in a typed report uses `tolerance.range` with decimal strings and an `inclusive` boolean for each supplied bound. For example, `{"lower":{"value":"19.95","inclusive":true},"upper":{"value":"20.05","inclusive":true}}` represents `19.95 mm ≤ value ≤ 20.05 mm`. The `tolerance.unit` field supplies `mm`. Omit either bound for a one-sided range.

The operator can read a request's existing status with `eng_sk status REQUEST_ID`. The command retains the original full job record. The task detail includes a read-only `control` recommendation derived from recorded job fields. It does not execute that recommendation or run another lookup. For `FAILED` work, the control identifies the recorded failure and names an explicitly authorized recheck only when the receipt records a stable failure. For `BLOCKED` work, it names `eng_sk decide` only when the receipt records an authority or decision gap. Incomplete evidence lookup details point to the retained job field without repeating query arguments. The MCP `summary` response includes the same compact control recommendation after checking the project, session and state owner. A preparation error reports the operation and standard-input locator without creating a job receipt. The CLI returns exit code `1` for a request without a usable result: `FAILED`, `BLOCKED`, `UNKNOWN`, `HELD`, `QUARANTINED`, `CONFLICT` and `INTERRUPTED`, and a claim whose process ended. `INTERRUPTED` gives `0` for `recover`. `CANCELLED` gives `0` for `cancel` and `status`, and `1` for `execute`, `resume` and `dispatch`. CLI errors keep exit code `2`; MCP errors retain the JSON-RPC error code and place the sanitized reason and request locator in structured error data.

The operator can request the task-scoped recall projection with `--detail task`:

```sh
eng_sk status REQUEST_ID --detail task
```

The task projection identifies `request_id`, current job `status`, recall `scope`, a `receipt_revision` cursor, all matching `references`, `diagnostics` and `more_references`. Each reference carries its original `kind`, `id`, `revision` and digest, project and scope, provenance, recording time, `eligibility`, `reason`, `authority` and `memory`. Recall kinds include working state, verified case memory, failed or blocked attempts, pinned knowledge evidence, decision routes, decisions, project decision rules, receipt conflicts, stage results, procedure revisions and authorized project-log references. The job record keeps each failed, blocked or interrupted attempt in `failed_attempts`, with its status, `failure_code`, cause and time. A later repair of the same request keeps that list. The projection then returns a `failure` reference with `failed_status`, and its `status` field gives the current request status. The projection preserves competing records as separate references. It reports `ELIGIBLE`, `STALE` or `UNKNOWN` for reuse eligibility; an old decision can remain visible with `UNKNOWN` or `STALE`. The projection assigns `authority: NONE` to candidate records. A recalled decision's `permission` field reports its recorded disposition; the recall result itself grants no permission.

The status command scopes records to the current project and session owner and matches the request's object, purpose, stage and input digest where those values exist. If the existing request records `function`, `occurrence` or `interface`, recall also matches each recorded value and returns those values in `scope`; task `purpose` remains the requested operation. A missing optional context value leaves the legacy scope shape unchanged. A `decision-rule` reference names one project decision rule that applies to the operation, purpose, domain and conditions of the request. It gives `rule_scope` and `expiry`. A project rule applies to each session of the project. The projection omits an expired rule, a withdrawn rule and a rule with a different condition. When several rules match one field, each reference has `UNKNOWN` eligibility and `reason` names the owner decision. A verified case result is `ELIGIBLE` only when its method revision, input digest, comparison conditions and result artifact digest still match. Missing pins or an unreadable artifact produce `UNKNOWN`; changed pins, method revision, input or comparison conditions produce `STALE`. The projection keeps an unavailable or malformed optional recall namespace in `diagnostics` and preserves independently verifiable references. Reading task status does not update the journal.

A `conflict` reference names one receipt conflict of the task. `differing_fields` names the fields, `alternatives` gives the value of each receipt, `decision` gives the recorded owner decision or `null`, and `open` gives the command that reads the task.

Use the returned `receipt_revision` to request references recorded after that view:

```sh
eng_sk status REQUEST_ID --detail task --since RECEIPT_REVISION
```

The command returns `change_status: "CHANGED"` with the later references, or `change_status: "NO_CHANGES"` when the cursor remains valid and no later reference exists. It returns `change_status: "UNKNOWN"` with a reason when the cursor is unavailable or invalid. Preparation gives every decision rule and every conflict, then the newest other references up to 200 rows in total. `reference_count` counts all references. When `more_references` is `true`, `next` gives the command that reads the rest. Keep the same request ID and task scope when comparing receipt revisions.

Expand one reference by its exact kind, ID, revision and original digest:

```sh
eng_sk status REQUEST_ID --detail task --reference KIND ID REVISION DIGEST
```

The command returns `status: "FOUND"` and the matching `record` only when all four identity fields match a reference in the current task projection. It returns `status: "UNKNOWN"` with the supplied reference and a reason when the exact original identity or digest is unavailable. Use the digest from the projected `reference` object.

The `prepare` operation reads scoped recall directly. The prompt route reads the records of each related object. They surface matching candidate references and eligibility without requiring a status command. A route or recalled reference supplies no execution authority. The launcher checks current permissions and evidence before an operation. Legacy version-1 journal records remain readable; a record without the pins needed for comparison remains visible with `UNKNOWN` reuse eligibility. The recall projection copies no database and does not rewrite historical records during reads.

### Follow the decisions of a request to each source

`eng_sk status ID --detail decisions` lists each decision behind a request, a decision, a conflict or a goal, oldest first, and each source that these decisions use:

```sh
eng_sk status REQUEST_ID --detail decisions
```

The command starts at the ID and follows the goal, the conflicts, the stage authorization, the earlier decisions, the reused receipts and the evidence pins. `decisions` holds the records of the owner and the records of the system. `sources` holds each claim or pin with its publication, locator and revision, and `used_by` names the records that use it. Between a choice and its previous one, `changes` names each claim that is new, absent or different. `missing` names each link and each publication that the journal does not hold. The command writes nothing.

A text with an absolute path or a protected word, such as `password`, stays in the journal. Its field is `null`, `text` says `withheld`, and `missing` names the field and the command that shows it to the owner of the record:

```sh
eng_sk status ID --detail record
```

This command gives the stored record with each text. The decision of an owner rule gives the owner and the scope of the rule in `rule`.

A goal run records each decision of the system before its effect. A record holds the action (`continue`, `stop`, `ask`, `leave_out` or `select`), the choice with its alternatives, the reason, the input, the rules, the sources, the level of freedom with the one who set it in `level_set_by`, `flags`, `missing` and `warnings`. `warnings` repeats the open points of the earlier requests of the goal, up to its completion and in the report. No later step changes a record. `intact: false` marks a record that differs from its digest, also in the recall. `intact` is `null` for a record without a digest. The digest gives no protection against a person who writes both. An identical decision adds no record. A request outside a goal gets a record only when a stored receipt or a rule selects its result.

### Read goal transitions and delivery state

The goal journal records the previous revision, project, actor, origin session and affected requests. An exact `Stop goal GOAL_ID` targets the currently owned goal in this session. Use the complete ID, for example `Stop goal beta:2` or `Stop goal task 7`. Enclose an ID with sentence punctuation in backticks, for example ``Stop goal `trial!`.``, including when the same prompt contains other work. A wholly quoted stop instruction supplies no command. An unresolved ID appears in `unavailable_goal_stops`. A revision preserves its stop until a scoped owner decision authorizes resumption. A stale request reference holds its own goal. A shared producer can still serve another eligible goal with matching request evidence when the operation permits it. Local workers check the stop before claiming work, starting the worker and publishing its output. The CAD stage check applies the current goal restriction before authorizing a handoff. Model dispatch checks current eligibility before reserving, sending and admitting a result. It checks the original claim again during provider work and at verified receipt admission. A local, CAD or provider result can stay available at its original claim or handoff revision after a stop or revocation blocks its use. A provider charge can still have a receipt when the result cannot be admitted. A goal that first becomes eligible after the owner ends the originating claim cannot use that claim to publish a result. An eligible goal can resume the interrupted local request with a fresh claim when the request allows retry.

Use `eng_sk recall` or the SessionStart context to read the current session’s pending goal delivery IDs. Record an explicit receipt with `eng_sk decide` using `action: "goal_delivery_ack"`, `event_id`, `delivery_id` and `transition_id`. The receiver verifies the project, actor and session before acknowledging. Repeating the same receipt changes nothing. Reading the context leaves the delivery pending until the receiver acknowledges it.

### Find earlier work by its object

`eng_sk recall TEXT` finds earlier work without a request ID. The text is a request or the name of an object:

```sh
eng_sk recall "Review the drawing of bay 4. Do not change the model."
```

For a failed task with the object `Bay 04`, the reply gives `status: "FOUND"`, the match `the request names the object`, and one reference for each record of the task. Each reference holds the task fields of the task projection, `match` with `reason` and `terms`, `task` with the request ID, and `unresolved` with the recorded next action and reason. Open the original with `eng_sk status TASK`.

The command compares names in this order:

1. The same words, for each letter case, accent and separator: `P-101`, `P101` and `p 101` agree. `Bay 04` and `bay 4` agree.
2. Each word that identifies the object. Words such as `review`, `drawing`, `mechanical` or `IFC` identify no object alone. When one word of the recorded name stays without such a word, and the request names another object with a number, the name is incomplete. The request `su-02-recall-replies` gives the record `task recall` with the reason `the request names recall and does not give task; the request names su 2, and the record does not`. `context.subject.state` is then `not_recorded`.
3. A shared identifier, such as `bay 04`.
4. The name without its number or code. The request `the cooling loop` gives `Cooling loop L1` and `Cooling loop L2`. The reason names the missing part.
5. At least two shared words that are half of the words of the recorded object.

A word with one changed letter can agree; the reason then says `similar spelling only`. Another number after the same word names another object: `bay 07` does not give `Bay 04`, and `1.5` does not give `1-5`. When a second identifier agrees, the record stays and the reason names the difference. The command compares words and not meanings, so a synonym finds nothing. It also joins `mΩ` and `MΩ`: read the unit in `scope.object`.

A request can name several numbers. `Pumps 1, 2 and 3`, `bays 4/5`, `bays 04-06`, `bays 4 to 6` and `panels LP-3, 4 and 5` give each object of the list or the range. A number of a list can also count something, as in `bay 04, 2 defects`, and `4,5` can be a list or a decimal number. The command gives each candidate and the reason names the reading: `number 2 read from a list`, or `the request gives 4 to 6 and the record gives 5`. `1,5` and `1.5` agree, and so do `水泵3号` and `3号水泵`. In `bays 4, the damaged 5`, the word `damaged` describes bay 5 and the command finds both bays. When other wording hides the object name of a number, repeat the name.

The place of a name in the request changes the result:

- **Separate restriction or stop order:** the sentence `Do not touch bay 4.` and the order `Stop the bay 4 correction.` name no subject. The command does not search their objects.
- **Review before work starts:** `Do not start before you review bay 4.` lets recall find the evidence for bay 4. The command keeps `authority=NONE`, and the prerequisite still governs starting work.
- **Restriction inside a sentence:** `Review bay 5, do not touch bay 4` and `Review bay 5 without touching bay 4` give both objects. Bay 4 comes last with the reason `the request names the object only in a restriction`. The restriction ends at the next comma or at the next action, such as `and review`. The command recognizes the verbs of a change, such as `touch`, `change`, `edit`, `move` and `remove`. After another verb, the object has the usual reason.
- **Quotation:** `Review the drawing of "Bay 04"` gives Bay 04, because no other word names an object. In `Explain the label "Bay 04"` the quotation is data, and the command does not search it. Write the name without quotation marks to search it.

Each page gives 200 references, `total` and `next`. For the sources `documents` and `helpers`, a page gives 40 references each. `--limit N` sets another number for the whole page, and `--limit all` gives every reference in one reply. Run the command in `next` until `next` is `null`; the pages hold each reference one time. When a record changes between two pages, the cursor returns `status: "UNKNOWN"`, no reference and exit code 1. Run its `next` command to start again. `other_sessions` gives the number, the newest time and the statuses of the tasks that another session of the same user holds for the named object. It gives no request ID. `other_sessions_next` gives one row for each of these sessions, the newest first: `session`, `count` and the `command` that reads its tasks. The command only reads: `resume`, `recover` and `cancel` still refuse a task of another session. For the text `-`, the command reads standard input. A page of a text over 4,096 characters gives a `next` command with `-` and the field `next_input`: supply the same text again.

Without a text, `eng_sk recall` gives each task of the project, user and session, also a task without an object. `context.subject.state` is then `not_named`, and the gaps of `goal` and `work` say that no request exists. The other sources stay `not_searched`, because a search needs a text.

`required` holds the project decision rules and the receipt conflicts that concern the request. Every page repeats them. A rule is `ELIGIBLE` when the request gives each value of the rule. A rule is `UNKNOWN` when the request lacks a value, and `reason` names that value: find it before you apply the rule. The command omits a rule that names another object, operation or value. `--operation NAME` supplies the operation. `--task REQUEST_ID` names the current task. Only a record with the complete scope and the pins of that task can be `ELIGIBLE`. Every other related record is `UNKNOWN` or `STALE`: check its scope and pins, then use `prepare`. A match grants no permission.

#### Read the context of a request

The field `context` groups the records for the request. Each page of one search repeats it:

- `work`: the [instructions for the kind of work](#read-the-instructions-for-the-kind-of-work) and the state of each permission.
- `subject`: the subject text, the recorded `objects` and one `state`. `named`: the request names recorded objects. `ambiguous`: two or more recorded objects agree with one name, or one object has records with different `occurrence` values and the request names none of them; a gap lists them. `not_recorded`: no record holds the object, or each record gives a part of its name only and the request names its object with a number that no record holds. `not_named`: the request names no object. `tasks` lists the request IDs that the request names by an operation or by their ID. When the request names several objects and one has no record, a gap names that object when it has a number or a code.
- `goal`: the request without its restrictions, with `operation` and `mode` from the prompt route. A value is `null` when no route agrees.
- `exclusions`: the restrictions of the request, the exclusions of the earlier tasks and the restriction lines of the documents. `origin` is `request`, `task` or `document`. The task exclusions come from the condition fields `exclusion`, `exclusions`, `exclude`, `excluded`, `constraint` and `constraints`. A task text with an absolute path or a protected word, such as `token` or `password`, stays in the receipt; a gap gives the field, the task and the `eng_sk status` command that reads it.
- `instructions`: the project decision rules with their recorded rationale, their `owner` and the `event_id` of the approval, and the instruction files that the policy check reads, such as `AGENTS.md`. A file item gives `path` and `sha256` and no text: read the file. If a decision-rule rationale contains private text, recall keeps the rule reference, omits the rationale, and gives an `instructions.rationale` gap.
- `decisions`: the current choice between options, each route choice and each conflict choice of the asked objects. The object that the request names comes first, and the newest choice comes first for one object. `match` gives the reason why the object agrees with the request. An item gives `chosen`, `reasons`, `rejected` with the reason of each option, `conditions`, the claims `for`, `against` and `undecided` with their kind and source, `policy` with the owner rules at the time of the choice, `authority`, `recommendation`, what opens the question again in `reopen`, `flags` and `missing`. `text` states the same facts in sentences. An absent field of an old record is `null`, and `missing` names it. `reuse.authority` is `NONE`: compare the values in `reuse.needs` first. `open` is the command of the complete chain.
- `failures`: one item for each failed or blocked task, and for each task with an earlier failed attempt. `cause` is the recorded cause. It is `null` when the record holds none, or when it holds a path or a protected word; a gap gives the reason and the command that reads the record. A `failure_code` names the kind of a failure and is no cause: it stands in its own field and in the gap. `causes` gives each different cause of the task, the oldest first, with `failure_code`, `attempts`, `first` and `last`. `attempts` is the number of failed attempts of the task. For a stage of a recorded route, `blocks` names the stages that need it and `independent` names the others.
- `failures.groups`: one row for each different cause of an object and an operation, the row with the fewest runs first. The reader counts each original request and its linked rechecks as one run. Each try counts as an attempt. A retry is each further attempt of a run, and a request with `recheck` is a retry of its earlier run. The row gives `runs`, `attempts`, `retries`, `inputs` (the number of different inputs), `failure_codes`, `tasks`, `statuses`, `first` and `last`. The command joins texts that differ only in the capital letter at the start of a sentence, in spaces or in the last period: a changed number, unit or word gives another row. Two kinds of a first word keep their capital letter, because the letter can change the meaning: one letter, such as `V` and `v`, and two letters that can be a unit, such as `Mg` and `mg`. A letter before an apostrophe and a further letter, such as `L'huile`, joins. The field `same_cause_as` of a [record](#record-work-outside-the-launcher) joins two causes in other words. `cause` is the text of the oldest task, and `causes` gives each text when the row holds several ones. `cause` is `null` for the attempts without a readable cause.
- `counterexamples`: with `origin: "procedure"`, each counterexample of the active revision of the procedure and of the revision that a task used, with `expected: true` when the row states expected values. `read` is the command that shows it. If an entry lacks its input or reason, the reader reports the procedure in `diagnostics` and returns the other entries. With `origin: "task"`, a verified task whose check rejects the result.
- `unfinished`: each task without an end. `process` is `RUNNING`, `ENDED` or `UNKNOWN` for a claimed task. `effect.state` is `unknown` when the journal holds a prepared publication, a handoff or a sent request without a result; `target` names its recorded target. Compare the target with the receipt before another run. `none` states that the journal shows no effect. It proves nothing about a program that writes outside the launcher. The command does not open the target, and it gives no permission to run, resume, recover or cancel the task.
- `earlier_work`: each verified task whose method, input and artifact pins agree now, with its recorded `conditions`. `scope` gives the recorded identity, such as `purpose`, `stage` and `occurrence`; the task items of `exclusions`, `failures`, `changed_sources` and `unconfirmed_work` give it too. A condition with a path or a protected word is absent, and a gap names it. Check the scope before reuse. The item grants no permission, and its reference stays `UNKNOWN`.
- `reported_work`: each record of [work outside the launcher](#record-work-outside-the-launcher). An item gives `status: "REPORTED"`, `task`, `revision`, the recorded fields, `missing` and `authority: "NONE"`. Its failures also stand in `failures` and in the groups, with `corrections` and `statuses: {"REPORTED": N}`, and its counterexamples in `counterexamples` with `origin: "reported"`. A text with a path out of the project or a protected word is absent, and a gap names the field and the command that reads it. `first` and `last` stay `null` for a reported failure. An item that a later record replaces has `replaced_by`: a list of `task`, `revision` and `status` of each later record. The items without this field come first. A replaced launcher task has the same field in `failures`, `earlier_work`, `changed_sources`, `unconfirmed_work` and `unfinished`; its status and its receipt stay unchanged.
- `changed_sources`: each verified task whose method, input, artifact or stage changed. `state` is `changed`, and `reason` names the check. Do not reuse the result before a new check.
- `unconfirmed_work`: each verified task without a found change, when a pin or a file is absent. `state` is `unknown`, and `reason` names the absent part, for example `missing task identity pin: stage`. Its result stays readable. Check the absent part before reuse.
- `gaps`: each field without a record, and each source that the command did not search or read completely, with the command that searches it. The command fills no gap.

Each list gives `total` and its first 200 items. `--limit` sets another number. `more` gives the command for every item when a list holds more. The command recognizes a restriction by its words, such as `do not`, `never`, `without touching`, `exclude`, `except`, `skip`, `leave X alone` and `out of scope`, in English and French. `Audit Bay 04, the roof is out of scope` gives the goal `Audit Bay 04` and the exclusion `the roof is out of scope`. When no comma, bracket, dash or conjunction separates the two, both fields keep the whole text. A question about an exclusion, such as `Which parts are out of scope?`, stays a goal. A document gives an exclusion only when the line or the passage names the identifier of the request, such as `Bay 04`, or a recorded object of the request. `text` holds the sentences with the restriction. Another passage stays in `references`.

The request also retains `the roof must not change` as a preservation restriction beside the audit goal. The statement supplies no edit permission. A physical performance condition such as `the roof must not leak` stays in the goal.

`memory` names the role of each reference in one of five values:

- `working`: the state of a task.
- `episodic`: a verified case, a failure, a record of reported work, a stage result or a private log.
- `semantic`: a document or a knowledge record.
- `procedural`: a procedure, a script or an instruction file.
- `decision`: a rule, a conflict, a route, a choice or a preference.

`status: "EMPTY"` does not prove that no earlier work exists. `searched.tasks` gives the number of tasks of this project, user and session, and `searched.without_object` the number of tasks that record no object. When no task matches, `searched.compared` names the compared fields, and `searched.every_task` gives the call that lists each task.

The exact name of an operation or a request ID also finds its task, with or without an object: `Continue the shaft-balance work` gives each task of the operation `shaft-balance`. The match reason is `the request names the operation NAME` or `the request names the request ID`. The letter case is free. A name of one plain word, such as `audit`, matches as the whole text only, because it is also a word of other requests. A match gives no permission.

The command writes nothing in the project, and it stops when the harness is off.

#### Search the other sources of the project

Without `--source`, the command searches the tasks. Repeat `--source` for several sources, or use `--source all`:

```sh
eng_sk recall "Why does the mixer M20 stop?" --source documents --source helpers
```

- `tasks`: the project journal.
- `documents`: the passages of the Markdown files. A passage is a heading, a paragraph, a list item, a table row or a block of code. In a Git checkout, the command reads the tracked files and the new files that Git does not ignore. In another folder, it reads every Markdown file outside hidden folders.
- `helpers`: the programs of the computer in the key `programs`, the libraries of `pyproject.toml` in the key `libraries` (both on the first page, [programs of the computer](../reference/client-setup.md#find-the-programs-of-the-computer)), and each function, method and class of the Python, TypeScript and JavaScript files, by its name, its description, its body and its path, each Python program without a function and each `.sh` file as a complete program, and the program files directly in the folder `scripts`, by file name, function name and text labels. The search also reads the folder `_local/tools/`, which the Git of the project ignores. Equal code appears one time: from a file of the project, or else from the file of `_local/tools/` with the newest date, with `equal_functions`, the number of the other equal ones. The description is the docstring in Python, and the comment directly above the function in the other languages. A constant, a field or a property that holds a function counts as a function. When several functions start on one line, the reference ID of each further one gives its column, as in `dist/app.js#L1C41`. A Python function that calls `connect` of SQLite without a read-only mode in the call, or a function such as `open_writer`, gets the label `Writer` in its text. A request with the word `writer` and a word for a database, as in `each writer of a knowledge base file`, gives these functions first, and those of the test folders by their words. A function that receives an open connection has no label. The command reads the same files as for `documents`, without installed libraries (`site-packages`, `node_modules`). `languages` in the source row names the languages of this call. A program file in another language gives no row: the outcome is then `incomplete`, and `reason` gives the count, the suffix and the paths, up to 100 for each suffix, with the command that names each one.
- `procedures`: the installed procedures and the staged contracts. `available` and `availability_reason` state the present use.
- `preferences`: the recorded writing profile and decision preferences.
- `knowledge`: the knowledge collections of the project, through the same search as `search_kbs`. `expand` names the tool and the arguments that read the original.

Describe the passage or the function in your own words:

```sh
eng_sk recall "Which temperature does the tomato need at night?" --source documents
eng_sk recall "the function that reads the value of an energy meter" --source helpers
```

The reply gives the best references first:

1. A line or a function that names an identifier of the request, such as `M-20`. Another number after the same word is no match. The other words of the request give the order of these references, and the match reason names them after `the passage also holds`. An identifier in more than 40 references separates nothing when more passages hold its words than hold the rarest other subject word, such as `SHA-256` in `read a manifest and verify the SHA-256 of each listed file`. Its passages then stand in the next group, by all their words, and a restriction in such a passage stays in `context.exclusions`.
2. A passage that holds words of the request. First stand the passages that hold two words with one third of the weight of the request words that the files hold, or one word with this weight when the files hold no rarer word of the request. A word has a greater weight when fewer passages hold it. The headings above a passage, the first row of its table and its path count too.
3. Each other passage with a word of the request, after all others. Its match reason ends with `it holds few words of the request`, and `few_words` in `sources` gives their count inside `total`. A word that is only an action or a number gives no match. An IPv4 address, such as `10.0.0.7`, is one word and can name the object alone, also beside a letter, as in `v1.2.3.4`. A single digit counts only beside its name, as in `bay 4`.
4. Test data after the project files of the same group, with `origin: "test data"`. A file is test data when a folder of its path has a word such as `test`, `fixtures` or `benchmark` in its name, a program lies below this folder, and no project document reaches the file through links.

`reference.id` names the file and the first line, and `locator` gives the lines. `finding` holds the complete passage up to 600 characters. For a longer passage it holds the 600 characters around the sentence with the greatest weight, and `finding_characters` gives the length of the passage. Read the lines in the file for the complete text. For a function, `finding` gives the signature and the first sentence of the docstring.

`absent_words` in `sources` gives the words of the request that no passage holds. They remove no passage: `What is the maximum weight for the crane hook?` finds the passage on the crane hook when no file holds `maximum` and `weight`. A match then covers only the other words of the request, so read the passage before use. Replace them by the words of the project: the command finds no synonym. `near_words` gives for each absent word the `words` of the files with the same beginning, the nearest first, and their `total`. The list shows 100 words by default, and `more` then gives the command for each word. An empty list says that no word is near.

With `documents` and `helpers` as the only sources, and `helpers` among them, the text can describe a function. A clause that stops an indefinite object and states the time or the condition of the stop, as in `stop a process group after its launcher ended`, and `without` with a change of an indefinite object, as in `write a zip archive without overwriting an existing file`, describe one. The search reads all of these words. `Any`, `each` and `every` state the reach of an order, so `Stop any further work`, `Stop an upload to the archive` and `Build a parser without changing any file` stay orders. A target with `running`, `you` or `I`, work on a new part of a program and `without changing a file` stay orders too. In a doubt the order keeps its effect. The description states no kind of work, no permission and no obligation, and a gap of `work.permissions` says so. Each other order keeps its effect: a definite object (`Stop the pump test`), everything, `now`, `please`, a sentence that starts with `do not` or `never`, and `Fix the reader without deleting any file`. An order on a definite object gives its hits too. The hook and a recall with another source read each stop order and each restriction as an order. In a request to read orders, `and stop orders from a sentence` names more text to read. A separate order such as `and stop the pump test` retains its cancellation duty.

`main_words` in `sources` tells if a match holds the subject of the request. `words` are the rarest subject words of the request, absent words included. `together` counts the matches that hold all of them, and `fewer` counts each other match. With `together: 0`, `note` says that no match holds these words together: the matches then share only a part of the request. This does not prove that the function or the document is absent, because its author can use other words. Each match stays in the pages. A request with one subject word gives no `main_words`.

The first call reads each file. `reading` in the source row states the work of the call: `files_read`, `files_stored` for the files whose words were already stored, and `seconds` for both. The words of the files stay in `$XDG_CACHE_HOME/engineering-skills/recall`, by default below `~/.cache`, in files that only the user can read. The next call reads the changed files only, and it reads each shown passage from its file again. You can delete this folder.

`procedures` and `preferences` use the name comparison of the tasks. A stored procedure gives the source that its author states in `procedure_source`. The recall withholds a text of the author that holds a path out of the project or a protected word. `withheld` then names the field and the reason, and `read` gives the command that shows the text. `knowledge` searches the words that identify the object. A row of these sources has `eligibility: "UNKNOWN"` and `authority: "NONE"`: open the original before use.

The comparison uses words in each script, also scripts with combining signs such as Hindi, Tamil and pointed Hebrew. A synonym, a translation and a Hebrew or Arabic name with vowel points in one text only find no match. Write the name as the source writes it. A line that shares only a number with the request is no match.

When the knowledge collections give no record, `recovery` names the cause for each collection and gives the records of the other steps. These records are no matches, and `total` does not count them. `recovery` shows as many records, and as many documents of each cause, as `--limit` allows. When it holds more, `recovery.rest` gives the `command` that shows all of them, and the `tool` with the `arguments` for the next part. The [search guide](kb-search-backend.md#result-without-a-match) defines each cause and each step.

`sources` gives one row for each source with `total`, `shown` for the references of this page, and one `outcome`:

- `complete_with_results` and `complete_no_match`: the command read the whole source. `complete_no_match` states that no passage or name agreed by these rules. It does not prove that the object is absent.
- `incomplete`: the command did not read a part. `reason` names each part, such as a file with a syntax error, a file or a folder without read permission, or a collection without a search index. A tracked file that is absent from the folder is no part of the source.
- `unavailable`: the source gave no answer.
- `not_searched`: the request did not select the source. `search` gives the command that searches it.

`status: "INCOMPLETE"` states that no reference matched and that one source has an unread part. An unread part of one source keeps the matches of the other sources. `total` counts every match of the searched sources, and `next` reaches each one. With several sources, the first 40 documents and helpers stand before the procedures, the preferences and the knowledge records, and the other documents and helpers stand at the end. A changed file or collection ends the cursor.

A collection without a search index can use the time limit of 6 seconds for that source. Build its index to shorten the search.

Run the demonstrations from a source checkout. They use invented records in a disposable project:

```sh
uv run --offline --no-sync python -B benchmarks/task_recall.py
uv run --offline --no-sync python -B benchmarks/source_recall.py
uv run --offline --no-sync python -B benchmarks/clear_recall.py
uv run --offline --no-sync python -B benchmarks/right_recall.py
uv run --offline --no-sync python -B benchmarks/project_context.py
```

### Recover the work of an earlier session

A new session, a compacted session and another agent hold no text of the earlier conversation. The project journal holds each recorded task. Read it in this order:

1. **Read the start text.** The Claude plugin gives the router and then `Recorded work of this project:` with one JSON object at each `SessionStart` event. It holds `total`, `unfinished`, `failures`, `counterexamples`, `reported` and `other_sessions_next`. With an active project log, a last line `Project log:` gives the command that writes one entry into this log. `reported` gives each record of work outside the launcher with the word `REPORTED`, its result and the number of its open points. Each list shows representative rows, and a field such as `failures_omitted` gives the number of the others. The adapter groups records by their status, operation, or review state and includes representative rows and omitted counts. A shown unfinished or reported task supplies its full identifier and exact status command, such as `eng_sk status TASK_ID`. The scoped `eng_sk recall` command enumerates the remaining records and returns a continuation for further pages. Both readers recheck current access. Startup does not replace an active prompt continuation. A project without a recorded task gives the router only. `unreadable_records` gives the number of defects in the records; the other records stay in the list. A task with a defective field stays too, and `diagnostics` of `eng_sk recall` names the field. A task with a defective session belongs to no known session, so the list leaves it out. If recall cannot verify a task record, its diagnostic names the task when the caller owns it and the name can appear in the reply. A record without verifiable ownership keeps an unnamed diagnostic. `object` is `null` when the recorded name holds a path or a protected word, and `withheld_objects` gives the number of these names. A row for the attempts without a recorded cause gives `cause: null` and their `failure_codes`. `unavailable:` states why the script cannot read the journal; the session starts without the list.
2. **Read every record.** Run `eng_sk recall`. A client without this plugin uses the same command. Add the name of an object to read its context only.
3. **Read the work of another session.** Run the `command` of `other_sessions_next`.
4. **Ask for the permission.** The list gives no permission. Run, resume, recover or cancel a task only when the user asks for it in the present session. The launcher checks the project, the session, the revision and the authority again before each effect.

`/eng_sk_hook session off` removes the list. Work that no command recorded is absent from the journal: [record it](#record-work-outside-the-launcher). A session name is no protection: one user owns the journal.

Run the demonstration from a source checkout. It uses invented records in a disposable project:

```sh
uv run --offline --no-sync python -B benchmarks/session_recovery.py
```

### Select a software delivery responsibility

Use `Load the software architect`, `Load the product owner` or another exact responsibility from the [profile catalogue](../profiles/disciplines.md#software-delivery-responsibilities). A role-only prompt acknowledges the scope and waits. Name the task to request work, for example `Use the UX designer to propose an import recovery flow`. The route includes the responsibility ID, concept revision and professional profile. A named responsibility guides the response. The author still supplies the decisions, acceptance and any permission to make changes.

Scope a restriction to a responsibility or the whole profile. `Do not use the software developer` excludes that responsibility. `Do not use the software engineer` excludes the owning profile. A request outside the responsibility's discipline asks for clarification before a dependent action. The [local vocabulary](terminology.md) preserves separate English and French senses and historical revisions.

## Record work outside the launcher

The launcher records its own tasks. An agent that changes files or examines a question without the launcher records this work with `eng_sk record`. The command reads one JSON object from standard input:

```sh
printf '%s' '{"id": "winch-angle", "object": "Harbor gate winch", "goal": "Stop the gate at 90 degrees", "files": ["src/winch.py"], "result": "The gate stops at 90 degrees.", "checks": {"passed": ["test_winch, 4 of 4"], "failed": [], "not_run": ["test with a load"]}, "failures": [{"failure": "the gate stops at 12 degrees", "cause": "the switch reads the raw count", "correction": "convert the count with the gear ratio"}]}' | eng_sk record
```

| Field | Content |
|---|---|
| `id` | a name for the record. Without it, the command makes one from the content |
| `object`, `goal`, `kind` | the name of the object, the aim and the kind of work. A later request finds the record by its `object` |
| `files`, `sources`, `open_points` | lists |
| `result` | a text or a JSON value |
| `checks` | an object with the lists `passed` (ran and passed), `failed` (ran and failed) and `not_run` (did not run) |
| `failures` | a list of `failure`, `cause`, `correction`, `code` and `time` |
| `decisions` | a list of `decision`, `reason` and `alternatives` |
| `counterexamples` | a list of `reason`, `input` and `expected` |
| `commit`, `date` | texts, as the writer gives them |
| `continues` | the ID of the earlier task or record |
| `replaces` | optional: the ID of the record or task whose result is no longer valid, or a list of IDs |
| `steps` | optional: the steps of the work in their order. A step is a text, or an object with `run` and one command |
| `discipline`, `protocol`, `protocol_revision` | optional text identifiers for the scope of a decision |
| `duties`, `observations` | optional maps with the same duty IDs. Each duty names what the decision requires. Each observation states what happened and cites its evidence. |
| `corrects` | the number of the revision that the writer read |

An item of `failures`, `decisions` or `counterexamples` can be a text. The text is then the `failure`, the `decision` or the `reason`. The text of a failure is never its cause. An item of `failures` can hold `same_cause_as`: the ID of a record that states the same cause in other words. `missing` names no absent optional field.

The reply gives `status: "REPORTED"`, `id`, `revision`, `state`, `missing`, `unknown_fields`, `authority: "NONE"` and `read`, the command that shows the record. `id` always starts with `reported:`.

1. **State what you know.** Each field can be absent. The record keeps an absent field empty, and `missing` names it with the part of the replies that it affects. An empty list states that there is none. The command invents no value, date or cause. `recorded_at` is the time of the storage and not the date of the work.
2. **Correct a record.** Send the changed fields with the same `id`. The command adds a revision (`state: "CORRECTED"`) and keeps each earlier revision unchanged. A field that you leave out keeps its value, and `null` empties it. Equal content gives `UNCHANGED` and writes nothing. With `corrects`, `later_revisions` names the revisions that you did not read. Several agents can write at the same time.
3. **Replace a result.** Use the same `id` to correct one record. Use `replaces` when a new piece of work gives a new result for an earlier one: both records stay, and each reader shows `replaced_by` on the earlier one. The prefix `reported:` can be absent. An unknown ID, the ID of the record itself and an ID of another session give a row in `missing` and no mark. Records that replace each other in a circle get no mark, and one gap names them. Two results without this link both stay without a mark: no program decides between them.
4. **Read a record.** `eng_sk status ID` gives the present fields. `eng_sk status ID --detail record` gives each stored revision. `eng_sk recall`, the prompt hook, the start text of a session and `eng_sk delegate` give the record with the word `REPORTED`.

`REPORTED` states that the launcher ran nothing and compared nothing: no file, commit or check. The record is never `VERIFIED`, gives no authority and satisfies no check. The launcher never uses its result in place of a calculation. `resume`, `recover`, `cancel` and `recall --task` refuse its ID.

The command refuses, with exit code 2 and without a write: an input that is no JSON object, a duplicate field, a number that JSON does not permit, an `id` with a control character, a path out of the project or a protected word, an `id` of another session, and each call while the harness is off. A field with an unknown name stays in the record, and `unknown_fields` names it.

A text with a path out of the project or a protected word, such as `token` or `password`, stays in the record: the recall, the prompt hook, the start text and the assignment leave it out. The check knows these paths:

- a path with `../`, or a path that starts with `~/` or `~NAME/`, with a drive such as `D:/`, with a share such as `\\HOST\` or with `file:`
- a path below `/Applications`, `/Library`, `/Users`, `/Volumes`, `/cygdrive`, `/data`, `/etc`, `/home`, `/media`, `/mnt`, `/net`, `/opt`, `/private`, `/root`, `/run`, `/srv`, `/tmp`, `/usr`, `/var`, `/workspace` or `/workspaces`
- each absolute path at the start of an item of `files` or `sources`

Another absolute path in a text, such as `/api/orders`, has the form of a route, and the replies show it.

The recall shows an `object` with a protected word, because the request names it. It leaves out an `object` with one of these paths or an access value, and no request finds this record by its object.

A value that holds more than 200 lists or objects inside each other, below the third level of its field, also stays in the record. A gap of the recall names the field and the command that reads it. The recall gives the other fields and the other records.

```sh
uv run --offline --no-sync python -B benchmarks/reported_work.py
```

This demonstration in the source checkout uses an invented record in a disposable project.

#### Check the evidence for each decision

Use `eng_sk record` for work outside the launcher. For example, this synthetic record needs a source and a calculation.

```json
{"id":"trial-a","object":"Cable drop","duties":{"source":{"requires":"load rule"},"calculation":{"requires":"voltage drop","unit":"V"}},"observations":{"source":{"status":"no match","evidence":"search 7","inventory_match":true,"retrieved":false}}}
```

Read `eng_sk workflow-usage --request-id reported:trial-a`. The first duty identifies a retrieval miss. The second lacks an observation. Neither establishes that the knowledge base lacks the rule. Use the original record to resolve each numbered duty. Send the complete revised observation map with the same record ID after recovery.

An observation needs `status` and `evidence`. For `observed`, compare any explicit duty `expected`, `unit` and `revision` with `actual`, `unit` and `revision`. This comparison checks exact values only. Keep tolerances and engineering acceptance in the governing method. Record `wait`, `excluded` or `refused` with reasons. For any discrepancy, supply only facts the evidence establishes. Record resource availability in `available`, inventory presence in `inventory_match`, retrieval and use in `retrieved` and `used`, and execution and delivery in `executed` and `delivered`. Only a complete inventory check with `coverage` equal to `complete` and an `inventory_revision` supports absence within that inventory. Preserve alternative causes, conflicting sources and the next check in the record. The launcher grants no authority from these reports.

`decision_coverage` also compares active and completed goals with their own stored requests, checks and targets. It reports gaps independently of event capture. A matching job shows stored evidence only. It cannot certify current validity. Capture counts new revisions and sends a finding for a revision with new failure entries. It omits record text and ignores unchanged retries. Check the journal when capture fails.

### Store a correction of the user

When a message of the user corrects the assistant, the prompt hook adds the field `store_correction` to its reply. The field gives the command and the fields of the record. The agent reads the value in the message, sends the record at once, and the next recall gives it. The hook stores nothing and needs no event capture. The rules read English and French, and they miss some corrections. For example, "That is wrong." alone gives no field. The field takes the place of references to earlier work when the reply is full. It never takes the place of an owner rule or a conflict.

### Answer a proposal from repeated work

The `plan` command returns proposals without writing a job or decision. The plan lists route IDs, affected scopes and stage IDs in `control.scope`. It includes `control.command` only when alternatives exist and no revision conflict prevents a choice. After `choose` or `authorize`, read the decision with `eng_sk status EVENT_ID --detail task`. After `prepare`, read the work request with `eng_sk status REQUEST_ID --detail task`. The event ID identifies the decision. The request ID identifies the prepared work.

The reader separates explicit disciplines, protocol revisions and method identities. A complete group also requires the same object. Incomplete scope permits a text match for review only. `review_only` marks these cases. No group authorizes adoption. Earlier decisions retain their original proposal IDs. New IDs include scope, so check the evidence before carrying an earlier decision forward.

`proposals` of `eng_sk workflow-usage` compares the records and the tasks of the session. It writes nothing and activates nothing.

| `kind` | Evidence |
|---|---|
| `rule` | one cause in two or more runs. `text` gives the cause and each recorded correction |
| `script` | equal `steps` in equal order in two or more records, and each step has `run` |
| `procedure` | the same, with at least one step in words |

A proposal gives `id`, `kind`, `tasks`, `count`, `text`, `against` (what speaks against it, for example two different corrections or a replaced record), `decided` and `authority: "NONE"`. `id` stays equal while `count` grows. To answer a proposal, record the decision under `proposal-` and its `id`:

```sh
printf '%s' '{"id": "proposal-PROPOSAL_ID", "decisions": [{"decision": "write no script", "reason": "the printer changes next month"}]}' | eng_sk record
```

`decided` then gives this decision, and the row stands last. `proposals_withheld` counts the tasks with a path out of the project or a protected word in a cause, a correction or a step: such a text stands in no proposal. A record without `steps` and without a cause gives no proposal. With `--request-id` or `--goal-id`, the reply holds the proposals that name one of these tasks.

This demonstration in the source checkout uses three invented projects: a machine part, a 3D model and a subject knowledge base. It shows a second task that uses the corrected result of the first one, two claims that disagree, the proposals and the targets of the improvement loop.

```sh
uv run --offline --no-sync python -B benchmarks/project_loop.py
```

## List DreamOn groups and tasks

Use `eng_sk /eng_sk_dreamon list groups` to read retained cause groups. Use `eng_sk /eng_sk_dreamon list tasks` to read retained tasks, including closed tasks and tasks whose evidence has gaps. Use `eng_sk /eng_sk_dreamon list tasks --group "GROUP"` to read the tasks of one group. The selector accepts the group name, `group_N`, a full object hash or a hash prefix. Names use Unicode normalization, case folding and normalized whitespace. Prefix a selector with `name:`, `id:` or `hash:` to select a field. An ambiguous selector returns every candidate and no tasks. The terminal reader reports missing names, membership and identity metadata in `missing`; restore the affected source or run the existing consolidation writer before retrying. The reader does not consolidate or change the database.

Each task includes its current finding revision and saved attempts. For an applied correction, the reader compares the private receipt with the task, saved run ownership and recorded check outcomes. A missing or mismatched receipt leaves that proof unverified. Each group includes its saved membership revision and member revisions. `proof_applicability: not_revalidated` means the listing has not checked whether a historical receipt still applies to the present checkout. An ID or a listing grants no repair authority. DreamOn returns these private descriptions in the local terminal.

## Improve an area with DreamOn

Run `eng_sk /eng_sk_dreamon review` for private selection reasons and draft recommendations. The report lists risks, comparable measures, draft operations and later outcomes. Conflicting objectives preserve queue order. DreamOn checks the prerequisites of the requested operation. A private effect receipt takes priority for reconciliation.

To follow a correction, include an `effect_review` in the scoped finding. Supply the correction revision and time, baseline and later ordinary exposures, local goal check receipts and observed costs. See [the comparison rules](../kb/IMPROVEMENT-LOOP.md). Missing checks, recurrence or uncertain benefit require review. DreamOn never replays work for measurement or reverses a change on that basis.

Run `eng_sk /eng_sk_dreamon run` to run the complete process. `eng_sk /eng_sk_dreamon` has the same effect. The run takes each eligible finding in turn until none is left or a limit that the caller sets. For each finding it consolidates existing evidence, analyses one cause, investigates and proposes a correction, checks authority and verifies an authorized effect. A finding with a missing item is stored as `INCOMPLETE`, and the run takes the next finding. A pending helper assignment for one finding stops no other finding. A fault of one finding stops only this finding: the run writes the reason to the project log, `status` lists it in the field `blocked`, and the run takes the next finding. The reply states the examined count, the total, each stop with its count and the continuation. An interrupted run resumes and repeats no completed finding. Logging, DreamOn capture and DreamOn compact work during the run. The run first starts the helper assignments that earlier runs saved. A run that finds another DreamOn tool at work waits for its end. A second run stops with the ID of the present run.

When a project-log read has a gap, DreamOn continues with verified records and reports the failed paths and reference ranges in `missing`. Capture records each damaged complete frame, conflict and pending submission before advancing the intake position. `coverage` gives the contiguous byte position, the independent verified byte ranges and the starting offset of a partial tail. Compaction retains verified ranges and retries the pending range when a verified copy returns. `review` exposes the owner session's observation trace from the journal to the parent or component finding. A report without a matching capture record can still support a draft. The trace gives that case an unresolved disposition and leaves the log reference empty.

An unreadable run receipt retains its run ID and any independent ownership in `run_work`. DreamOn defers the corrections that depend on that receipt or on incomplete log history. Other findings continue through their applicable stages. Restore the affected source or receipt and use its recorded continuation. DreamOn keeps malformed queue bodies in `damaged_work` and restores an item from its original evidence when the source still supplies it.

```mermaid
flowchart LR
    A["Command run"] --> P["Check for a stop before starting work"]
    P -->|stop during startup| Q["Keep queued findings for the next run"]
    P -->|continue| J["Read verified log ranges and run ownership"]
    J --> B["Draft each eligible finding and observation"]
    J --> K["Save gaps, affected operations and source continuations"]
    B --> L["Compare first-cause claims and check any earlier correction"]
    L --> C["Assess the prerequisites of each requested operation"]
    C --> D["Keep the draft and defer each dependent effect"]
    C --> E["Check the exact grant and replay for eligible effects"]
    D --> F["Continue independent findings"]
    E --> F
    F --> G["Save finding attempts and report coverage"]
    K --> G
    C --> H["Offer scoped analyst, author or review work"]
    H --> I["Reopen evidence and reconsider the affected finding"]
    I --> L
```

DreamOn compares applicable first-cause claims for the same failed operation, input, required output, observed result, protected behavior and proposed effect. Different explanations can support the same correction. DreamOn records `CONFLICT` when the evidence requires incompatible results or effects and refuses that effect. Missing comparison evidence yields `UNKNOWN`. When that evidence is the only blocker, DreamOn defers the dependent operation and continues independent findings. For an earlier correction, DreamOn checks the exact commit and its actual parent, and checks the named test against the parent and current checkout. A matching source record or checked answer can reopen the saved patch or earlier-commit check when the finding, selection and assignment still match. If comparison evidence disappears during a patch trial, the [guarded effect procedure](dreamon-effects.md#compare-first-cause-claims) defers the patch only after verifying rollback, the unchanged checkpoint, the current grant and the absence of an effect receipt.

| Command after `eng_sk /eng_sk_dreamon` | Action |
|---|---|
| `on`, `off` | Start or stop continuous operation. Neither command starts an iteration. |
| `on --area engine`, `off --area project` | Set an area override. The four areas are `engine`, `project`, `memory` and `knowledge`. |
| `off analyse`, `on propose memory`, `on implement engine` | Set an automatic stage flag at project or area level. Area choices take precedence. |
| `capture` | Collect pending events once. Preserve evidence and skip compaction. |
| `consolidate` | Compact log entries, retain original references and save the current finding revisions. Compaction groups records. Compression encodes bytes and uses a separate storage policy. |
| `analyse` | Rank current findings and examine one. Keep required repeat checks distinct. |
| `propose` | Check causes, compare alternatives and record evidence gaps. |
| `implement`, `fix` | Check an existing proposal and the [owner grant](dreamon-effects.md). Apply and verify the correction once. [The start of a run is the permission for its corrections](#permission-of-a-run). |
| `status`, `review` | Read saved choices, effective settings, cursors, budget and stop condition, or inspect evidence and decisions. |
| `stats`, `report` | Read existing measures or render [Markdown and JSON](reporting.md). Use `report analyse` or `report ITERATION_ID` for one stage or iteration. |
| `recover-report ITERATION_ID` | Rebuild one local report from the saved evidence of the original receiver. Return the earlier delivery state. |
| `on automatic-full`, `off automatic-full` | Permit or stop the [complete process after an event](#automatic-full-mode). Only the owner types these two commands and confirms at the terminal. |
| `stop` | End the present run after its present step. The queue keeps each result. |
| `run --helpers 3` | Let 3 helpers work at one time. The default is 10. |
| `run --focus TEXT` | Take only the open findings that match a file, an ID, a word or a level. The option can stand several times. `review --focus TEXT` lists the same findings, and `--material` adds one sheet for each group with the named code and the probable tests. [Focus of a run](dreamon-effects.md#choose-a-focus-for-a-run) gives the rules. |
| `run --group SELECTOR` | Select one cause group by its name, readable ID, full hash or unique hash prefix. Pin the saved group membership and use the scheduler representative for its shared repair. |
| `run --task SELECTOR [--task SELECTOR ...]` | Select one or more exact tasks. DreamOn can continue an exact task when another selector is ambiguous or missing. |
| `run --resume PASS_ID` | Restore the saved selection for this project and receiver. DreamOn checks each original revision and representative before it continues. |
| `status --pass PASS_ID` | Show the selected pass scope and its current helper assignments. |
| `run --fixes 3` | Commit at most 3 tested corrections in this run. DreamOn defaults to 5 corrections. The `fixes` key in `dreamon-limits.json` changes the default. The command takes precedence and allows values above 5. |
| `run --iterations 3`, `run --until-idle` | Confirm a loop at the interactive terminal for this launch only. Read each report before the next start. A stop, a budget limit, failed delivery or lack of distinct work ends the loop. |

Use `run --area engine` to examine each eligible finding of the engine area. Use `area run engine` for the [legacy engine workflow](#legacy-area-controls). The terminal rejects `run engine`, `on engine` and `off engine` because earlier clients used those forms for other operations. Run `eng_sk /eng_sk_help dreamon` for the replacement forms. In `eng_sk menu`, paste the DreamOn command with or without the `eng_sk` launcher name. Check the command before confirming a write. Bare `stats`, `status`, `report` and `review` read existing evidence. Only `export stats` requests the legacy HTML page. When an area includes journal findings, follow the review command. Use the guarded `implement` stage for journal corrections.

Append an area to limit a single stage, for example `eng_sk /eng_sk_dreamon analyse knowledge`. Manual stages work while continuous operation is off. They leave settings intact and never launch a prerequisite. When a stage lacks current input, inspect `review` and the named prerequisite. A changed finding needs consolidation. A failed implementation retains its evidence. Check the original receipt before retrying. Technical checks grant no publication rights and establish no physical capacity or user acceptance.

Use `review --finding FINDING_ID --area engine` to read the exact finding and any representative. The commands `analyse`, `propose` and `implement` select the requested finding. The legacy `run --finding FINDING_ID` reports the group representative in `selection.representative` and uses its assignment when the finding belongs to a cause group. Add `--revision REVISION` to select the exact finding in a run. A stale revision yields the recorded and requested revisions. A correction allowance limits corrections. Draft and evidence work for other findings continues. The batch report separates selected finding revisions, attempts, helper events and verified effects. `resume_from` gives the next unexamined finding when a run-wide resource limit stops the pass.

A report callback failure preserves the iteration and delivery ID. A single run continues independent findings. A loop requested with `--iterations` or `--until-idle` stops before the next iteration and keeps the remaining selection for continuation.

### Request help for one DreamOn decision

Investigation, proposal and fix assistance default to `on` when the selected stage needs judgment. Use `off assist-fix` to disable fix assistance, `on ask-assist-fix` to require an owner decision, or `off agents` to disable all three methods. Append an area such as `memory` to narrow a setting. An applicable `off` takes precedence over `ask` and `on`. The current setting affects the next decision and launch. It grants no access, write, spending or automatic iteration.

#### Start the helpers from an interactive client

The prompt client uses one place for each group in `helper_groups`. A group holds its place while any question in it still needs an answer. The host adapter uses one place per packet. `--helpers N` limits places in either caller. The setting does not limit the findings that the run can examine. The status field `helper_assignments` lists each outstanding question for the original receiver, including questions offered by earlier passes.

Type `/eng_sk_dreamon run`, or `/engineering-skills:eng_sk_dreamon run` with the Claude Code plugin. The prompt hook starts the run as its own process and returns at once. No hook time limits the run. The reply gives the run ID, the status command and the stop command. `/eng_sk_dreamon stop` works as a prompt too. With assistance on, the hook gives the client agent a short context. The context holds the commands that read a packet, record an answer and resume, the plugin agent `engineering-skills:dreamon-helper` and the assignment IDs that wait now. The run saves more assignments while it works, and the field `helper_assignments` of `status` lists those of the session. The context holds no evidence text. The agent keeps at most the `--helpers` number of helpers at work. The run waits for their answers, examines each answered finding again and saves the next assignment. It ends when no assignment waits, when the user stops it, or when no helper answered for `helper_seconds` of `dreamon-limits.json`. The default is 3600 seconds. With assistance off or `--helpers 0`, the hook blocks the prompt and shows the run ID and the two commands. The private file `dreamon-run.log` in the state folder holds the reply or the fault of the last run that the hook started.

The process of a run holds the lock `dreamon-start.lock` until its end. A second prompt at the same time starts no process and names the run of the first prompt. After the prompt returns a run ID, `stop` can record a stop for that ID while the child starts, before the child publishes its running or waiting state. The stop reply includes `status: RECORDED` and the run ID. The child checks the request before starting work and retains the queued findings for the next `run`. A run with `--finding FINDING_ID` from a prompt waits in the same way for the answer of its helper and continues with it. The stop command also ends a wait for the knowledge server, and the next run repeats this search.

A helper assignment belongs to one session. A prompt run can stop waiting while the client helper keeps its place. The original receiver can still answer each issued question. An explicit stop returns client work for later assignment unless the host has reserved a dispatch. The host resolves an uncertain dispatch through lookup or cancellation. For an older packet without a client reservation or a host dispatch event, another session can ask again after the saved hold time. A new receiver gets its own request ID.

A terminal starts no helper. There the reply says that helpers are unavailable, keeps the assignments and continues with the other findings.

Run `eng_sk /eng_sk_dreamon run`. Use `run --finding FINDING_ID` to select one existing finding by its ID from `review`. When the result includes `pending_assignments`, the original receiver can hand the scoped question and visible references to its authorized host agent. The original host records dispatch and worker execution using the assignment ID. The worker returns an answer, partial result, discovered local source or missing-source reason. For `ask`, enter `/eng_sk_dreamon confirm ID` in the trusted interactive `eng_sk menu` before advancing the pending stage. A waiting run does not hold this confirmation back. Use the same project and session to record the return and resume the original iteration. [Host handoff and return](dreamon-effects.md#review-an-investigation-assignment)

Before DreamOn asks a helper, it searches the local sources of the finding: the project log records and their linked records, the files and lines that these records name, the Git history of these files, the tracked tests and each knowledge base that the finding names. `investigation.local_search` in `review` lists each search with its query, result, total and sources. A record that states its component, expected behavior or first failing step fills the matching item. Two records with different values fill no item. The knowledge search has no time limit of its own. The number `seconds` in `dreamon-limits.json` limits the run and its searches. The result `NOT_RUN` names a search that this limit stopped, and the next run does this search.

`proposal.information` is `INCOMPLETE` when an item is missing, and `proposal.missing` names each one. The helper packet gives one definition for each missing item and the readable evidence. A [typed answer](dreamon-effects.md#answer-each-missing-item) gives a value, a source and a quoted text for each item. DreamOn opens each source itself. A field without a checked source stays missing, and the reply names the field and the reason.

`review` shows `proposal.draft` for the finding and each linked observation. For example, a source that identifies an earlier remedy supports a comparison through the original caller at the predecessor and the current revision. The draft keeps the source claim, planned check and executed results in separate fields. When the draft lacks a fact, read `unresolved` for the supporting producer and `next_check` for the proposed comparison. `report BATCH_ID` lists the recommendations from the original pass. The originating session can read its saved drafts and assessment revisions.

`proposal.assessment.operations` lists conditions for drafting, economic claims and the guarded correction operations. An incomplete cost estimate affects the economic claim. A conflict over the target branch withholds the affected correction. An [exact effect grant and guarded replay](dreamon-effects.md) still govern each repository change.

For a failure with a known component, include a `scope` object on that failure in `eng_sk record`. Give the requirement, component, revision, conditions and applicable constraints. The journal returns a notice for a mismatched duty. Inspect the named duty in that revision, correct the observation and retain the original. The detached collector cannot send a same-turn notice.

### Continuous operation and evidence

First activation enables capture, consolidation and deterministic analysis. Proposal and implementation each require a separate opt-in. Turning off capture or consolidation through DreamOn stops that scope. DreamOn preserves separate logging and explicit stage choices. Session and prompt hooks start the collector. A backlog, a report or repeated delivery never authorizes a repeated run. The project lock serializes work, so one worker runs at a time. No hook waits for the worker. Agents, schedules, saved settings and past sessions cannot grant a loop.

#### Automatic full mode

Automatic full mode is off by default. Only the owner changes it: `eng_sk /eng_sk_dreamon on automatic-full` or `off automatic-full`, with a confirmation at the interactive terminal. `help dreamon` states what the mode permits.

| Tool after an event | Mode off | Mode on |
|---|---|---|
| DreamOn capture and DreamOn consolidate for the new events | yes | yes |
| DreamOn analyse for one new finding | yes | yes |
| Older findings, proposals, local search | no | yes |
| Helper start or model request | no | no. It saves the assignments for the next interactive session. |
| Code change | no | only with the grant and the present authorization steps |

With the mode on, each event has a time limit of 60 seconds, and the next event continues the work. The number `automatic_seconds` in the private file `dreamon-limits.json` changes this limit.

#### Names of the DreamOn tools

Only `/eng_sk_dreamon run` is a DreamOn run. DreamOn capture, DreamOn compact, DreamOn consolidate, DreamOn analyse, DreamOn propose and DreamOn implement are its tools. After an event, the collector starts DreamOn capture, DreamOn consolidate and DreamOn analyse. The record of such a process has the action `after_event`. An earlier record has the action `background` and stays readable.

The field `tools` of `status` names each tool that worked outside a run and the DreamOn runs, with the number of uses, the start, the end, the inputs and the results of the last use. `last_run.tools` names the tools inside the last run. An earlier record holds no tool names, so its tools are absent there.

A run waits while another DreamOn tool holds the project lock. `status` then names the waiting run, and `stop` ends it before its start.

#### Permission of a run

A user or a coordinating agent that starts `/eng_sk_dreamon run` permits the tasks of this run in this project: helpers, corrections, tests and local commits. DreamOn records the start one time, with the starter, the time, the scope and the number of corrections. `status` shows it under `last_run.permission`. DreamOn asks for no second permission for one patch.

DreamOn proves each correction itself. The patch must fit its digest, its checkpoint and its files. The named test must fail before the patch and pass after it. DreamOn runs both tests [in the files of the project](dreamon-effects.md#prove-a-patch-in-the-files-of-the-project), without a copy. It then makes the local commit and deletes its own temporary files. A private reference in an added line refuses no patch: the commit goes on, and `warnings` of the entry in `fixes` names the file and the line. The commit leaves out a new file that `.gitignore` names and a file whose [marked text of a person](architecture/agent-guide.md#mark-the-text-of-a-person) the patch changes. `warnings` names each of these files too, and its change stays on the disk. `log_warnings` of the reply names each line of the new log entries that can hold a private value. A refused patch gives its reason to the next helper, also when the commit fails after the trial. DreamOn tries at most three patches for one finding, and a refused patch does not count toward `--fixes`.

DreamOn writes each refused, committed or earlier correction into the project log at once, with its cause, method, result and the `case` of its finding. A helper of a later finding with this case gets these entries. A helper can answer that a commit already corrected the finding. It names the commit and its test. DreamOn runs the test in the sandbox two times: on the commit before the correction with the test files of the correction, where the test must fail, and on Git HEAD, where it must pass. An error on the earlier commit counts too, and the closure keeps the error line. A name that is absent in the test, for example a function that the commit adds, shows no bug, and neither does an access that the sandbox denies. DreamOn consolidate opens each finding again that an earlier version closed after an error without its text. The commit must change a file that the finding names, and this file must exist before the commit. When the first commit of the file or of the test already holds the correction, the helper returns `patch_sha256` in the place of `commit`. This patch puts the bug back and changes no test. The test must fail with the patch and pass on Git HEAD, and the closure keeps the patch. DreamOn then closes the finding with the stop `already_corrected` and makes no commit. The field `already_corrected` of the reply lists the finding, the commit and the test. A commit that changes tests only can weaken the test while the program keeps the bug. For such a commit, `warnings` of this entry, the closure and the project log say that the commit proves no change of a program. A claim without this proof closes nothing, and the next helper reads the reason.

The permission covers no push, no `sudo`, no deletion of a project file, no knowledge base content, no hidden folder, no agent instruction file and no file with open changes. A run that an event starts has no such permission.

#### One read of the findings for each run

A DreamOn run reads all findings one time. DreamOn consolidate stores a mark of their sources in the table `inputs`: the entries and the compact results of the project log, the files of the loop folder and the bug log. Each correction of the run, `review --assignment` and `eng_sk record` take the finding from this read while the mark stays equal. A log entry of another agent changes the mark, and DreamOn then reads all findings again. The log entry that a run writes about its own correction changes no finding, so the run keeps its read. A finding of a check that stopped or warned, of the work journal or of an earlier effect always gets a new read.

#### One cause is one bug

DreamOn consolidate groups the findings. Findings of one area with the same cause text, component, check and knowledge base are one bug. One finding stands for the bug in the queue. `review` lists the other findings under `occurrence_ids`, and `run --finding` with one of them works on the bug. A generated identifier is no part of the cause text. A number is a part of it. Only for a finding about knowledge base content, a text of the form `CHECK.NAME: ITEM` gives the check as the cause, because the item is only the place. For another finding, only an item of one word with a digit is no part of the cause, and only when the name before it is not the file of the finding. A text that states no cause gives a bug of its own.

DreamOn consolidate also joins two reports of one bug in other words. Two findings are one bug when both conditions hold: the value of their equal words is 0.7 or more, and both stand in one workflow report or name one program file. A word that many findings hold has a small weight in this value. The finding of the bug names the sources of the other report in the field `same_bug`. `review --assignment` shows these sources in `context`, and `material` holds their log records. The correction closes both findings. The reply of the run and the log entry of the correction name both. DreamOn deletes no finding: `review` lists the other one under `occurrence_ids`.

The project database stores a readable `task_N` ID, a name and a full object hash for each retained finding with a known key. The finding keeps its ID and hash when its name or revision changes. DreamOn also stores a readable `group_N` ID, a name and a full object hash with each identified cause group that consolidation records. For example, when two reports of the same cause gain a third report, the group can keep its ID and record a new membership revision. Each membership revision names the representative finding and the revisions of the member findings. [DreamOn group evidence](dreamon-effects.md#retain-a-cause-group-and-its-member-revisions)

A DreamOn writer adds these fields to databases from earlier versions. Use `eng_sk /eng_sk_dreamon consolidate` to refresh group coverage from the current sources. If a source is unreadable, restore that source and repeat consolidation. DreamOn keeps the saved memberships and records other readable evidence.

A run leaves out four kinds of findings. `status` counts them under `documented`, and `review --documented` shows each record. The reply also lists each cause under `causes` with the ID of each of its findings, and `status` gives the number of causes under `documented_causes`:

- `content`: a finding of a check about the data inside a knowledge base, with the origin `loop-finding-` or with the field `kb` of a base under `kb/`. It waits for the analysis of the owner. A fault in the code of `kb/` is no such finding.
- `note`: a sentence of a workflow report that states only a check that did not run, a question to the owner or the state of a tag.
- `code deleted`: a finding whose code a commit deleted. Each file of its component is absent, or half of the functions in the brackets after the files are absent. `review --documented` names the commit of each deleted name under `deleted`. A file that the commit moved and a function that stands in another file keep the finding in the queue. DreamOn closes no finding of this kind. A restored file brings its finding back into the queue.
- `permitted`: the permitted stops of one function. The error is an `OSError`, also a `PermissionError`, or `harness.checks.Stopped`. Or an earlier log entry with the outcome `obsolete` names a stop with the same reason.

#### Level of a bug

A run takes the most important bug first. The report of a bug can state its level at the start of its text, for example `[high]`. `important` counts as `high`, `minor` and `nit` as `low`. One helper gives each other bug a level with a reason and a source, one time for each cause:

- `critical`: the bug loses data, exposes private text or stops the system.
- `high`: the bug gives a wrong result.
- `medium`: a function fails or is slow.
- `low`: the bug concerns a text or the comfort of use.

`eng_sk /eng_sk_dreamon level` lists the bugs without a level with their text and sources, 200 in one reply, and the levels that exist. `level --from 200` gives the next ones. The helper returns `{"dreamon_levels": [{"bug": "ID", "level": "high", "reason": "...", "source": "..."}]}` through `eng_sk record`. DreamOn refuses a source that the bug does not name and a second level from a helper. A text or a reason that can hold a private value gives a row in `warnings`. `eng_sk /eng_sk_dreamon level ID critical REASON` sets the level by command and replaces the level of a helper.

The order is: an interrupted correction, `critical`, `high`, the bugs without a level, `medium`, `low`. Inside one level the bug with more findings goes first. Bugs without a level keep the order of their recorded risk and their count. The same order decides which waiting assignment gets the next helper. A run holds a place for a helper when it did not yet examine a bug with a higher level. A level that arrives during a run changes the order of the findings that the run did not examine. `status` counts the bugs of each level under `levels`.

#### Bug log of the project

DreamOn consolidate reads the file `bugs.md` in the private folder of the project, beside the event file. Each entry with `Status: open` is a finding of the next run. An entry has this shape:

```markdown
12. **Title of the bug**

Status: open.
Bug: what the program does, with the file and the line.
Effect: what the user loses.
```

The file is append only. A later entry ends an earlier one in its status line: `Status: entries 5 and 12 corrected, entry 9 open.` An entry with another status is no finding.

A finding whose source is gone leaves the queue at the next complete read, for example a corrected entry or a case that the project log marks as `fixed`. Its record stays, and it opens again when the source returns.

#### Read what DreamOn does now

`eng_sk /eng_sk_dreamon status` says in words what DreamOn does now. It names a running worker, or the reason for the wait and the command that starts the run. It states when the last run ended and why, also for a run that failed, how many findings each stage holds, how many are `INCOMPLETE`, how many assignments wait for a helper and the action that continues the work. The command also runs as a prompt in an interactive client.

DreamOn reads the project log, owned journal revisions, workflow checks, memory proposals and area `findings.jsonl` files. Engine source checkouts use `tmp/improvement-loop/loops/AREA`. Other projects use `_local/improvement-loop/AREA`. The project journal holds `dreamon_stages`. The private database `_local/statistics/dreamon.sqlite3` of the project holds resumable work, area positions and iteration evidence. The [statistics reader](../kb/IMPROVEMENT-LOOP.md) uses the existing statistics database. Find the iteration reports under `tmp/architecture-results/dreamon/`. A failed report write leaves the SQLite evidence available through `report`.

To complete a finding without editing its original line, put a JSON object in `AREA/investigations/ID.json`. Use `investigation_id` from `review` as the filename stem when present. Otherwise use the file finding’s `id`. Copy `finding_revision` into the JSON object. Include `scope` and `investigation`. A tolerance, independent witness, protocol edition or other scope constraint in one observation requires matching evidence in the other. The [analysis module](../kb/dreamon_analysis.py) defines the scope fields, cause checks and remedy fields. For independent branches supply a `dependencies` map from each check to its prerequisites. An empty list means a direct observation. A missing prerequisite cannot establish a cause. Legacy checks without a dependency map retain their earlier order. Each check needs a result and evidence. Keep source claims, reasoning, contradictions, alternatives, independent checks and recovery separate. Optional `context_retrieval`, `transfer` and `effect_review` records compare the current scope against earlier use. Only later ordinary work with equivalent requirements and an identified correction can supply evidence of recurrence. A conflicting edition, stage, discipline, timing or unit prevents automatic reuse.

### Review a previous correction

Run `eng_sk /eng_sk_dreamon review engine` to inspect private journal observations. Each observation identifies the original record, revision, zero-based failure index and log reference. One event can represent several failures. A file list for several failures cannot assign a file to each one. The [resolver](../harness/dreamon_evidence.py) checks ownership, event identity and the failure count when available. It keeps unresolved links in `observation_gaps`. Keep the private review with the project owner. Use `eng_sk /eng_sk_dreamon report analyse engine` for a summary across recorded analyses.

An investigator can add `observation_reviews` to a revision-matched investigation. Each list item needs the exact `observation_id` from the private observation’s `id` and a local evidence locator in `evidence`. Supply `scope` for the observation, `remedy_scope` for the previous correction and `verification_receipts` for independent checks. Each receipt gives `scope`, `result` and `evidence`. Compare the requirement, revision, component and conditions. Include every applicable constraint, including units, tolerance and procedure revision. The reader treats imported results as claims. It verifies an earlier remedy only against a matching local check registration and execution. Keep execution identity, integrity, applicability, independence, date validity and outcome separate.

For example, a check at a different voltage cannot verify a correction under the original conditions. The private review keeps the claim and identifies the next missing fact. A conflict requires evidence that explains the disagreement. If a link fails, check `investigation_error`, correct the link against the original revision and consolidate again. Keep each superseded review as evidence outside the active filename. A new source revision, investigation or matching agent reply can reopen the affected finding. An open proposal stops before implementation. The status command names `review` as the next action. A matching check establishes no permission to edit.

### DreamOn outcome coverage

Read `eng_sk /eng_sk_dreamon stats` for current and cumulative measurements. The reader counts a shared dispatch once across its eligible owners and includes failed attempt charges. It withholds managed cost per verified goal when an attempt lacks attribution, a price, a common billing basis or a settled result. The host can incur additional costs outside that ledger. A missing cost supplies no evidence of zero expenditure.

A version 2 assessment separates change from significance under the recorded conditions, uncertainty and equivalence rules. Earlier direction labels remain historical. For ordinary observations within the same scope, identify the comparable case with `case_id` and each independent occasion with `occasion_id`. Supply `required_k` (at least two), `independent: true`, `verified_success`, and the independent `check_receipt` reference in `evidence`. Supply `first_pass` when known. A retry stays within its occasion. The report counts first-attempt and after-repair successes separately. It withholds the fraction correct on every occasion when any group lacks the required evidence. Inspect missing check references and scope before reusing a result.

### DreamOn resources

With automatic full mode off, DreamOn analyse takes at most one new finding after an event. Each stage runs at most once per finding. Automatic work has zero external allowance. Manual acquisition can use a registered adapter only with owner permission. In the private limits file, set integer ceilings for `model_calls` and `tokens`, a finite nonnegative `cost` and a wall time in `seconds`. External spending defaults to zero. A manual loop shares these allowances across iterations. A missing measurement stops further governed paid dispatch. Malformed paid limits disable that dispatch while local evidence work continues. Limits grant no access. It preserves original evidence. To restrict local work, use the owner-private file `dreamon-limits.json` beside the journal, mode `0600`. Set nonnegative ceilings for `seconds`, `cpu_seconds`, `peak_kib`, `storage_bytes` (working database growth), `findings` and `depth` (steps after consolidation). The last two require integers. `interval_seconds` sets the minimum time between two starts after an event. `automatic_seconds` sets the time of the process after one event in full mode, 60 by default. Zero capacity stops work. DreamOn checks local consumption at stage boundaries and before a correction, and gives sandbox verification the remaining wall time. These checks do not impose operating system quotas on file I/O or memory. A budget stop preserves completed outputs. A missing price supplies no evidence of a zero ordinary-work charge.

### Legacy area controls

The following commands keep their original settings and area procedures. A legacy suggestion in `next` grants no write permission. For a stage correction or recovery, use [the guarded implementation stage](dreamon-effects.md) with its exact grant. Legacy `area auto on AREA` authorizes only collection and compaction.

`/eng_sk_dreamon area` turns the improvement of an area on or off and runs its iterations. Each area is off until the user turns it on.

| Area | What improves | What one iteration does |
|---|---|---|
| `engine` | the code, the rules, the skills and the documents of Engineering Skills | reads the issues of the project log for the targets of `tools/improvement-loop/targets.json`. It needs a source checkout. |
| `project` | the files of your project | reads the issues of the project log for the files that Git tracks |
| `memory` | the records and the results of your project | collects the events, compacts the project log, writes the proposals from repeated work, and cleans up |
| `knowledge` | the knowledge bases of your project | runs `kb/improve.py` with the input that you wrote |

First use, in the terminal of the project:

```sh
eng_sk capture on
eng_sk /eng_sk_dreamon area on memory
eng_sk /eng_sk_dreamon area run memory
eng_sk /eng_sk_dreamon area review
```

The third command gives `"status": "DONE"` and the path of the report. The fourth command shows each proposal.

| Command after `eng_sk` | Effect |
|---|---|
| `/eng_sk_dreamon area status` | For each area: `on`, `auto`, the last iteration, the issues and the change of the last iteration. `log` gives the waiting entries of each reader. `missing` names each source that the command cannot read. It writes nothing. |
| `/eng_sk_dreamon area on AREA`, `area off AREA` | Store the setting. `off` also ends the automatic mode. It stops no running iteration and removes no file. |
| `/eng_sk_dreamon area run AREA` | Start an iteration, or continue the unfinished one. |
| `/eng_sk_dreamon area auto on AREA`, `area auto off AREA` | Turn the automatic mode of the area on or off. |
| `/eng_sk_dreamon area review` | For each proposal: the text, the evidence, the test, the expected gain and one case against it. `missing` names each absent part. `next` gives the command that applies or answers the proposal. |
| `/eng_sk_dreamon export stats` | Write legacy iteration statistics to a local HTML page and return the path. |
| `/eng_sk_dreamon area share patch`, `area share pr` | Without a record, show the fields. With a record on standard input, call [the sharing step](../skills/verified-improvement/SKILL.md). |

**Reply of `area run`.** `status` has one of these values:

- `IDLE` means the engine or project has no open finding and no unfinished iteration. The command creates no empty iteration. Inspect `damaged` and `without_target` before concluding that the log contains no issues.
- `STARTED`: a new iteration of `engine` or `project` started. `next` gives the commands for the first issue and for the end. Example: iteration 2 after the end of iteration 1.
- `CONTINUED`: the last iteration had no end, and the command read the log again. Example: a second `area run engine` before the command `end`.
- `WAITING_FOR_AGENTS`: a step of `knowledge` waits for the files in `waiting_for`. Example: an agent must check 100 decisions. Repeat the command when the files exist.
- `DONE`: the iteration has its end. Example: one `area run memory`.
- `BLOCKED`: a program refused, and `reason` gives its text. The exit code is 1. Example: the project has no Git repository.

`run` starts no agent and sends no model request. `agents` is the maximum agent count that `kb/improve.py` prints before its work. `run` applies no change: `apply` stays a command of the user, and `APPLY_CHANGES` of `.env` decides for `knowledge`. An area that is off, a harness that is off and a second start give the exit code 2 before a program starts.

**One iteration at a time.** A project runs one iteration at a time. A second `area run` names the running area. The system frees the lock when the last program ends, so a stopped command needs no repair: repeat `area run AREA`.

**Measurement.** Read the engine or project report for the development interval, applied proposals and candidate test coverage. The memory report includes missing duty evidence. [The improvement loop](../kb/IMPROVEMENT-LOOP.md) defines the limits of these measurements.

**Files.** The iterations stand in `_local/improvement-loop/AREA`, and in `tmp/improvement-loop/loops/AREA` when the project holds `tools/improvement-loop/targets.json`. Git must ignore the folder. `project` writes `targets.json` there one time, and you can edit it. `knowledge` reads `iteration.json` there: write its [input](../kb/IMPROVEMENT-LOOP.md#iteration-input) before the first run. It also reads `run-config.json` when you add this file. An iteration keeps a copy of both files in `inputs/`, so an edit belongs to the next iteration. The [cleanup](../kb/IMPROVEMENT-LOOP.md#cleanup) at the end of an iteration removes files of earlier iterations and the files that the cleanup policy of the project names.

**Automatic mode.** `area auto on` needs an area that is on and the event capture. The prompt hook and the session hook then collect the events and compact the project log in a separate process. Without this mode, the hooks only collect the events. They start no iteration and send no model request. A client without one of these hooks starts nothing. All areas share one project log, so one area with `auto` is sufficient.

**Prompt hook.** In a chat, `area status` gives the settings and the running area. Each command that writes gives a preview. The terminal gives the complete replies.

**Sharing.** This command shows the pull request and pushes nothing:

```sh
eng_sk control --record '/eng_sk_dreamon area share pr' < request.json
```

The record holds the arguments of `share.py`, for example `{"out": "contribution", "repository": "OWNER/NAME", "base": "main", "head": "my-branch", "clone": "../clone"}`. A relative path starts at the project. Read `title`, `body` and `diff` of the reply `WAITING_FOR_APPROVAL`. To approve them, add `approve` with the value of `approval` and repeat the command.

This demonstration in the source checkout uses invented projects:

```sh
uv run --offline --no-sync python -B -m unittest -v tests.test_dreamon.RunTest
```

## Delegate a part of a request and check the return

`eng_sk delegate` prepares a part of a request for another agent. The worker uses `eng_sk delegate --build-return` to construct a draft from its assignment and observations. The coordinator uses `eng_sk delegate --check` to compare the worker's result with its separate receipt. Each mode reads one JSON object from standard input, starts no agent and writes nothing. Use `eng_sk delegate --help` to discover the terminal modes. If a mode is unavailable, check the project binding and loaded terminal revision. The Pi attachment and terminal binding have separate checks.

```sh
printf '%s' '{"request": "Review the wiring of panel E4. Do not edit any file.", "task": "Review panel E4 and write a report.", "inputs": ["wiring.md"], "outputs": ["report.md"]}' | eng_sk delegate
```

For a scoped project-evidence lookup, add `"evidence_lookup": {"query": "...", "sources": ["documents", "helpers"]}` to the delegation request. Select any distinct sources from `documents`, `helpers` and `procedures`. The assignment carries up to five advisory references per selected source, its source state and continuation. The receiver opens each applicable source and checks its scope; a reference grants no authority. The lookup is opt-in and does not change the default task-only recall.

1. **Send `assignment` to the receiver.** It holds the task, the request, the [instructions for the kind of work](#read-the-instructions-for-the-kind-of-work), the exclusions, the project rules, the paths of the instruction files, the decisions, the failures, the counterexamples, the unfinished tasks, the earlier work, the reported work, the inputs, the outputs and the fields of the return in `returns`. It holds no digest of an instruction file or an input: the receiver computes them from the bytes that it reads.
2. **Keep `receipt`.** It holds the expected digests, also of each present file of a folder in `outputs`, and the identity of each owner rule. Name the smallest output folder. The checker skips links and `.git`. If a link replaces an output or its parent, the checker reports a gap and checks the other outputs. Do not send it to the receiver.
3. **Read `status`, then `gaps`.** `CONFLICT` (exit code 1) states that the words of the task or an output contradict the request. `conflicts` names each permission and the text that refuses it. Change the task, or ask the owner. `READY` states that the command found no contradiction. It does not prove that the task stays inside the request.
   - `CONFLICT` on `edit`: the task changes an object, and the request asks for no change or refuses it.
   - `CONFLICT` on `edit`, and `outputs` leaves the output out: the output is a refused file, a file of a refused folder, a file whose name holds each word of a refused object, or a new file after `Do not write any file` or `Do not create any file`.
   - `CONFLICT` on `cancellation`: the task continues work that a stop order of the request names.
   - A protected target still conflicts when an explicit path or whole file or folder name matches a restriction. A hyphenated output folder containing a restricted word does not alone identify the restricted object. A global new-file refusal still blocks every new file, including one beneath a nonexistent output directory.
   - A gap for an output folder with files, when the request does not permit a change of them. The receiver can write new files only.
   - A gap `work.kinds` with the part of the task that starts with a verb of no known kind, such as `polish the terminal block`.
   - A gap for an absent input, for an existing output that the words of the request do not name, and for a task without an output.

   `request` and `task` can have several lines. Another control character stops the command, and the error names the field.
4. **Build the worker draft.** After writing the authorized report, the worker sends `assignment`, `read`, `obligations`, `written` and `retained` to `eng_sk delegate --build-return`. An ordinary terminal or legacy transport worker sends permitted file evidence as `{ "path": "report.md", "sha256": "64-hex-digest" }`, using the project-relative path and the SHA-256 of the bytes it actually read. For an exact chat passage in a plan-bound assignment, send its byte bounds and SHA-256. To open a path-only reference, the builder requires a matching current owner issue for a modern handoff or a handoff with an issue record. A trusted in-process host can pin the exact assignment for an ordinary request or a legacy transport handoff without an issue record. A withdrawal or supersession of a recorded issue blocks automatic readback even with a host pin. The worker packet grants no readback authority. Without readback authority, the builder preserves permitted observed digests and exact chat spans and reports `readback_authority_unavailable` for affected file references. `BUILT` and exit code `0` identify a usable draft, including a draft with missing evidence. The worker inspects `diagnostics` and recovers the affected evidence where current permissions allow. Malformed input exits with code `2`.
5. **Check the return.** The coordinator sends `{"receipt": ..., "result": ...}` to `eng_sk delegate --check`. It uses the builder's `result` object and keeps the separate diagnostics with the worker attempt. If the assignment revision and authority still apply, the coordinator can check a corrected return against the same receipt. If either changes, the coordinator prepares a current assignment and preserves the earlier receipt.

The return holds only `assignment_digest`, `read` (an object mapping each assigned input path to its observed SHA-256), `obligations` (one row per assigned ID with `state`, `reason` and `evidence` as a list of `{ "path": "project-relative/path", "sha256": "64-hex-digest" }`), `written` (a list of paths) and `retained` (a list of texts). An advertised `return_version` may also appear. Do not send a `summary`, `checks`, `report` or any other extra field inside `result`; put explanation in a named report file and cite its digest as obligation evidence. Read each input's bytes instead of copying a receipt pin. Write the report before hashing it, then keep it unchanged during the check. A rejected return retains its failed check; correct the return and run the same checker again. The check gives one of three results:

- `PASS` (exit code 0): the receiver read each file, each output exists, each obligation has matching project evidence, and the check found no unexplained change or refused worker effect. Unchanged inputs, instructions and sibling writes alone supply no evidence that the worker applied an obligation.
- `UNKNOWN` (exit code 1): a needed fact is absent. `missing` names absent obligation evidence, a missing or stale read, an absent output, an unattributed change, a kept text without an object of the request, or a changed owner rule.
- `FAIL` (exit code 1): a fact contradicts the assignment. `contradictions` names each mismatching digest, refused worker effect, conflicting ownership claim or kept fact without a request to remember.

When the memory request names a quantity dimension, the checker compares it with the dimensions of recognized units in the retained text. For `remember its voltage`, `E4: 24 V` can support a verified return. `E4: 20 kg` gives `UNKNOWN` because the text gives mass for that same panel.

A malformed object gives exit code 2. The checker verifies the return contract. Its filesystem scan covers files that the receipt pins and new files in `outputs`. The checker also checks each reported write and retained text. The English and French parsers can miss a synonym of a refused object.

Run the demonstration from a source checkout. It uses invented records in a disposable project:

```sh
uv run --offline --no-sync python -B benchmarks/conditional_instructions.py
```

### Check writes during parallel assignments

The checker lists observed filesystem changes separately in `workspace_changes` when it lacks a worker claim or receives conflicting ownership evidence. An unattributed change gives `UNKNOWN`. The checker continues to verify the worker's own output and obligations.

The coordinator can supply `concurrent_writes` beside `receipt` and `result`. Each observation contains the original `receipt` from the other assignment and a `writes` object mapping the independently verified paths to their current SHA-256 digests. For example, a coordinator with both receipts and a confirmed sibling write can build the check request with `jq`.

```sh
jq --arg sha "$observed_sha256" --slurpfile sibling sibling.receipt.json \
  '. + {concurrent_writes: [{receipt: $sibling[0], writes: {"notes.md": $sha}}]}' check.json \
  | eng_sk delegate --check
```

The coordinator obtains the path and digest from its own observation of the sibling assignment's write. The checker requires a distinct assignment, a permitted sibling output, a common previous digest or file absence, and the exact current digest. The worker's `result` accepts no concurrent observation. A matching observation classifies the change as `concurrent` and clears the missing write for that path. If the worker and a sibling claim changes to the same file from the same previous digest, the checker reports a conflict. If the sibling digest differs from the current digest and the worker claims no change, the checker leaves ownership open while independent checks proceed. Keep the original result and retry with verified evidence. If a sibling changes a required input or instruction, issue a new assignment against the current digest and check the affected work again.

### Name installer outputs before applying a preview

The coordinator uses the owner-authorized installer preview to name each exact project-relative file in the assignment's `outputs` before the installer applies that preview. The coordinator checks the project and the owner's scope, retains the preview identity with the receipt, and stops the installer step if a planned target exceeds that scope.

For a [project upgrade](../installers/multiclient/README.md#update-or-roll-back-an-installed-project) with `--keep-runtimes`, read the rows of `plan.json` under `paths` whose `before` and `after` differ. Copy paths for files that exist after apply. For a directory that exists after apply, list each file from the preview's staged `after` tree under that directory, including the package manifest. For example, when a preview changes the binding and adds a runtime with two files, the assignment names all three files.

```json
{"outputs":[".engineering-skills/binding.json",".engineering-skills/runtime/example/engineering-package.json",".engineering-skills/runtime/example/scripts/eng_sk.py"]}
```

For a [project-only hook activation](../installers/multiclient/README.md#install-the-project-owned-codex-sessionstart-hook), use the `files[].path` entries of the activation preview's `plan.json` and convert each absolute target to a path relative to the selected project. A preview that changes the hook definition and SessionStart ownership record gives these outputs.

```json
{"outputs":[".codex/hooks.json",".engineering-skills/native-session-hook.json"]}
```

When activation depends on the upgraded runtime, prepare its assignment after its own preview and before activation. Name any separately authorized generated package metadata in the assignment that generates it. If the preview changes, prepare the assignment again before apply and retain the prior preview and receipt. After apply, compare the actual writes with the named files and send the return to `eng_sk delegate --check`. The checker reports `FAIL` for a reported write outside `outputs`, including an extra file in a runtime directory whose expected files each have an exact entry. Installer checks verify retired paths if an upgrade includes cache retirement, since the delegation checker expects paths in `outputs` to exist after apply.

### Check a chat answer without a plan file

For an ordinary read-only review, supply the existing `handoff` with `format` set to `chat`. Omit `plan`, `requirements` and artifact outputs. For example, a coordinator can send this assignment through `eng_sk delegate` in a named session.

```json
{
  "request": "Review the clearance. Do not edit any file.",
  "task": "Check the clearance against the specified limit.",
  "inputs": ["measurement.txt"],
  "handoff": {
    "id": "clearance-check", "revision": 1, "worker": "reviewer-a",
    "role": "mechanical-reviewer", "activity": "audit", "scope": "bore-clearance",
    "format": "chat", "budget": {"seconds": 180, "calls": 0}
  }
}
```

Check the input list and any gaps before dispatch. Include the assignment digest in both `delivery.assignment_digest` and `result.assignment_digest`. Use the chat delivery fields below. Cite a specific nonempty passage for each duty using UTF-8 byte offsets and the passage digest. The checker rejects a whole answer, an offset inside a character or a changed input. If an input changes, issue a new revision for the affected review. A successful passage check establishes what the answer contains. The coordinator still needs to check whether the passage satisfies the duty. The checker reports assignment authority as `UNVERIFIED` without a current issue.

### Check a plan-bound handoff

The coordinator can supply a `handoff` object to `eng_sk delegate`. Use the same named coordinator session for preparation and verification. Name the assignment ID and positive revision, worker, role, activity, scope, format, time and call budget, and original plan path, revision and SHA-256. Name any worker who performed earlier work in `independent_of` when the assigned review requires a different worker. The existing permission check applies to the actual request and task wording. The return still supplies the path-to-digest read map and evidence for each obligation.

For a current assignment, supply `handoff.requirements` when preparing the receipt. Name the `case`, `discipline`, `artifact_revision` and `input_digest`. Map permitted source IDs to their project-relative `path` and `sha256` in `sources`. Supply the independent requirement inventory in `duties` and name its `reviewer`. A retrieval-only task with no independent technical duty uses `duties: []` and `reviewer: null`. Use the existing interactive `eng_sk decide` confirmation to submit `handoff_issue` with `event_id` and the complete `receipt`. The owner decision journal keeps the scoped receipt digest and revision. It stores no receipt or response body. Use `handoff_withdraw` with `event_id`, `assignment_id` and the current `revision` to end the issue. A subsequent issue for the same assignment ID needs a higher revision.

The worker separately reopens the plan, sources and prerequisites and computes each digest. Use `eng_sk delegate` with `verify` containing `receipt`, `worker`, `read` and `phase: start`. Immediately before a permitted file effect, repeat the check with `phase: before_effect` and the exact `effect` path. The terminal checks restrictions, current issue, file pins and the pre-effect target. It reports `effect_gate: BLOCKED` because terminal JSON supplies no independent worker identity. Preserve each result in the return's `worker_checks`. These records report what the worker checked.

An integrated effect-owning host takes the actual worker identity from its authenticated execution context. It supplies this name as `host_worker` to the Python verifier and retains the phase result before the effect. The host compares and controls its own effect, then gives the coordinator the ordered phase results and exact observed writes from the same issue and transport through the `observe_worker` callback. The terminal accepts no host observation in JSON. Without matching host evidence, an issued artifact return leaves the affected effect `UNKNOWN`. A separate eligible read continues with its delivery and evidence. A stale or changed issue pauses that dependent work. Another assignment and historical transport evidence remain available.

For a chat return, keep the assignment receipt with the coordinator. Use the actual received UTF-8 bytes from the host, encoded as base64 under `delivery.body`. Supply the coordinator-observed worker, assignment revision, scope, transport receipt and SHA-256 of those received bytes. Cite exact spans using byte indices `start` and `end` and the SHA-256 of the span. The checker recomputes the digest in memory and checks every cited span. The chat case needs no output file. The checker preserves its transport binding and does not save the chat body. An artifact return uses project file pins and keeps the existing output checks. The coordinator can attach observed calls, tokens and elapsed milliseconds. Missing measurements stay unknown. A changed plan, permission, scope or assignment revision blocks the dependent return.

For an issued chat return, cite the portion of the reply relevant to each duty. A span covering the entire reply does not establish a duty. The independent reviewer must match the issued reviewer, case, input, artifact revision, discipline, duties and permitted source locators. The review carries `evidence.handoff_scope` with `case`, `input_digest` and `artifact_revision`. The review status remains separate from transport, effect observation and owner decisions. A legacy receipt can show transport evidence while the current assignment remains unverified. A host library can supply a trusted live coordinator lookup when assignment metadata must remain in memory. An unavailable lookup blocks checks that require the current issue. Chat bodies remain in memory in both cases.

A coordinator can supply exact observed writes from the same verified worker and assignment. For a current issue, an independently observed undeclared write fails the effect check. A legacy return with an observed but undeclared write records the missing declaration. A change that only a concurrent assignment made supplies no evidence that the checked worker acted. The checker reports unknown effects when independent observation is unavailable. The engineering reviewer still checks whether the evidence establishes the requested result. An optional independent review names the assignment and delivery digests and applies the named discipline checks. Its verdict stays separate from the return-format result.

### Request a bounded discussion

Use the discussion projection only for an unresolved decision with different responsibilities. Name the decision, participants and roles, explicitly shared evidence, and maximum rounds. The existing terminal `eng_sk decide` confirmation accepts `discussion_consent` for the exact specification and `discussion_withdraw` for its identity. A current stop targeting the discussion or a participant returns `STOPPED` before reading shared evidence. It leaves unrelated assignments available. Use `discussion_withdraw` to revoke consent across later requests. The next `eng_sk delegate` discussion request rechecks consent, policy, source pins and the parallel-work setting. A follow-up round requires relevant objections tied to the permitted source and sends each participant their addressed objections. The result preserves dissent and the unresolved decision. The launcher prepares this briefing without sending it to the participants.

## Authorize a stage and check a repeated result

Use `eng_sk plan CASE.json` to read the current stage routes and their digests. The operator records `choose` with the exact returned `plan_digest`, `route_id`, `route_revision`, `route_digest`, `artifact_revision` and `scope`. The choice event also names the project, case path, stage ID and a new `event_id`. The launcher rereads the case and plan and rejects a stale route or a changed case.

The operator records a separate `authorize` event for a stage operation. The event names the exact project, route and stage identity, `scope`, operation, request ID, SHA-256 `input_digest` and a new `event_id`. A local operation can use `effects: []`; a CAD operation declares its authorized effects and target bindings. The operator places the returned `authorization_event_id` beside the route and stage identity in the request's `stage_ref`:

```json
{
  "project": "PROJECT_ID",
  "route_id": "ROUTE_ID",
  "route_revision": 1,
  "artifact_revision": "ARTIFACT_REVISION",
  "stage_id": "STAGE_ID",
  "scope": "ROUTE_SCOPE",
  "event_id": "authorize-REQUEST_ID",
  "disposition": "authorize",
  "operation": "OPERATION_ID",
  "request_id": "REQUEST_ID",
  "input_digest": "SHA256_OF_EXACT_INPUT",
  "effects": []
}
```

The operator submits the route choice and authorization event as separate JSON inputs to the `decide` command:

```sh
eng_sk decide < choose-event.json
eng_sk decide < authorize-event.json
```

The `prepare` and execution paths recheck the current case, route, actor, session, journal authority, request ID, input digest, authorization event and dependency pins. A stop, withdrawal, changed route, changed dependency, disabled component or changed project policy blocks the affected stage. The launcher also rechecks all active goals that name the exact request and checks cross-goal artifact preservation before worker dispatch and publication. Resume and recheck use the same current-goal checks. The launcher checks an authorized local output path and its `previous_digest` before running and again before publication. If the worker returns after its authority changes, the launcher retains the receipt and quarantines the candidate output. The launcher stops a procedure before the next step. A new authorized request can reuse earlier steps when the [step permission and dependency checks](procedure.md) pass. The previous target remains the current file. If the journal write that records a prepared publication fails, the launcher removes only the candidate file of this run. It keeps the worker result in quarantine. A registered candidate stays for `resume`.

A failed journal write after the worker run gives `QUARANTINED` with `quarantine_cause: "journal_write"`. The task view then gives the `eng_sk resume REQUEST_ID` command. `eng_sk resume` checks the inputs, the evidence and the authorization again, and runs the worker again under the same request ID. The failed run publishes no output. `eng_sk resume` refuses every other quarantine cause.

The launcher writes the journal to a file `.state.json.*.tmp` in the private state folder and then replaces `state.json`. After a stop between these two steps, the next write removes this file. It also removes each lock file in `claims/` that no process holds. A file `tmp*` of an earlier version stays, because its name does not give its owner.

A write to a record of the stage control needs an authorization event with its path. These records are the version record of `versions_path`, each file of `reviewer_records` and the case of an active route. Without the event, the launcher runs the procedure, keeps the output in the reply with status `INTERRUPTED`, publishes nothing, and names the function of the file.

The operator records `stop` against the affected stage to pause its queued work and invalidate its authorization. The task view reports the affected stages under `impact` and reports the next action under `control`. For a narrower scope, the operator withdraws the prior authorization by naming its exact `authorization_event_id`, revises the case and route, records a new `choose`, then authorizes the revised stage. In the new route revision each stage needs its own authorization. A stage with a declared `calculation` whose stage record, inputs, method, evidence and prerequisite results are equal then gets the stored result: `calculation_record.invocation_count` is `0`, and `reused_from.route_revision` names the earlier route revision. Each other stage runs. The operator uses `eng_sk cancel REQUEST_ID` to cancel one prepared request. The operator uses `eng_sk resume REQUEST_ID` to reconcile an interrupted local publication under its original request identity.

When a designated reviewer rejects a comparison, the reviewer records `disposition: "object"` with the exact stage identity and scope, reviewer `role`, current `review_record_id`, `comparison` and `evidence_pin`. The launcher checks the current reviewer record and requires its comparison and evidence pin to match. The objection invalidates affected queued stage effects.

The harness compares a repeated operation by its request fingerprint, procedure revision, input digest, conditions and evidence. Reusing the same request ID with changed request content returns `request ID conflict` with the name of each different field and no value. A matching verified local result returns its recorded result after the launcher rechecks the active procedure and result digest. When the contract needs no evidence, the reply gives `evidence_check.state: RECORDED_NOT_CHECKED` with the time of the first lookup, because the launcher does not compare the recorded matches again. A matching stable failure returns its stored cause and recovery reference. The operator resumes a transient failure under its original request ID when its prepared request still matches. For a fresh attempt, the prior receipt must belong to the same operation and have status `FAILED` or `VERIFIED`; the operator supplies a new request ID and a nonempty `recheck` reason with the prior request ID:

A procedure may declare `calculation` with `access: "read-only"`, `deterministic: true`, `inputs`, `assumptions`, `formula` and `result_reference`. One verified result then serves each request with the same basis. The launcher first checks the authority of the current request and of the source receipt again. The basis holds the procedure revision, host, policy, evidence, input, `object`, `input_revision`, `function`, `occurrence`, `interface`, conditions, route, artifact revision and prerequisite pins. A reused result keeps the calculation basis and reports `invocation_count: 0` with `reused_from`; a newly invoked result reports `invocation_count: 1`. The launcher excludes writes, effects that another component already started, results awaiting a decision and rejected results. Conflicting verified results with the same basis return `CONFLICT` and list their request IDs and result digests. Changed inputs, formula, assumptions, evidence, conditions or dependency pins prevent reuse. Each occurrence still needs its own current authorization and checks. The level of the new request also applies to a reused result. A procedure whose steps have their own files also reuses the result of one step: see [Run a procedure in steps](procedure.md).

`input.purpose` states the decision that uses the result. Send a request with its own purpose for each decision. `calculation_record.purpose` gives the purpose of this request: `input.purpose`, or the field `purpose` of the conditions when the input has none. `reused_from.purpose` gives the one of the source. `eng_sk stage` runs each case without the purpose and returns `purpose: "shared"`. The launcher then gives the program no purpose, and one result serves each stated purpose. A request without a purpose uses no result of another purpose. `stage` returns `purpose: "input"` when `calculation.inputs`, `definition.inputs` or `require_input` names `purpose`, when a case passes only with it, or when a file of the procedure names `purpose`. The program then gets the purpose, and each purpose has its own run. `purpose_note` names each such file that the contract does not cover. Add `purpose` to `calculation.inputs` when the result depends on it. Remove it from the file when it does not. A comment or a description text of a Python file does not count. A step with its own file gets its declared inputs only, so its text does not count. The launcher reads the text of the files: it does not find a name that a program puts together while it runs. A revision that an earlier version staged without the purpose shares nothing when its file names `purpose`. Another revision of an earlier version keeps its rule until the next `eng_sk stage`.

With `purpose: "shared"`, a number that the definition declares counts by its exact value: 3 mm and 0.3 cm use one result. Each other input field stays exact. A design revision is `input_revision` or the artifact revision of the route. A new design revision runs the calculation again, also with equal values. Declare a state inside one revision as an input: a return to an earlier state gives the result of that state.

A new run beside earlier results gives `calculation_record.not_reused`: `request_id` of the nearest earlier result and `differs` with each part that is different, for example `input.speed`, `input_revision`, `evidence` or `procedure`. `result rejected` and `receipt unavailable` name an equal basis whose result does not serve. The demonstration `uv run --offline --no-sync python -B benchmarks/result_reuse.py` in the source checkout shows these cases with invented procedures.

```json
{
  "request_id": "RECHECK_REQUEST_ID",
  "input": {"value": 3},
  "conditions": {"object": "fixture", "purpose": "conversion", "stage": "output", "input_revision": "R2"},
  "recheck": {"reason": "input revision R2 replaces the failed R1 input", "previous_request_id": "FAILED_REQUEST_ID"}
}
```

The `verify-bytes` operation compares one project file with a supplied SHA-256 and returns `PASS`, `FAIL` or `UNKNOWN`. The `compare-measurement` operation returns the numeric `delta`, comparison identity and applicable limit. Its identity contains `object`, `paired_revision`, `view`, `units`, `datum`, `frame`, `feature`, `comparison_scope` and `intended_claim`. Without a matching digest-pinned limit record, it reports `limit: "UNDEFINED"` and no physical assessment. With an applicable approved or source-pinned limit, it reports `PASS` when `abs(delta) <= limit` and `FAIL` otherwise. Both operations read the supplied project evidence without writing a job or journal entry.

```sh
printf '%s\n' '{"request_id":"byte-check-1","input":{"path":"result.json","sha256":"EXPECTED_SHA256"}}' | eng_sk execute verify-bytes
printf '%s\n' '{"request_id":"compare-1","input":{"measurement":{"object":"fixture","paired_revision":"A/B","view":"orthographic","units":"mm","datum":"centerline","frame":"local","feature":"bore","comparison_scope":"diameter","intended_claim":"dimensional agreement","delta":0.576}}}' | eng_sk execute compare-measurement
```

A `stage_findings` report section accepts a stage with `required_findings`, source records, and separate `draft` and `report` artifacts. Each finding cites its source kind, ID, revision and locator. Each artifact supplies its ID, text and structured findings with text quotes. The tool records the exact supplied artifacts and reports omissions, contradictory values and attribution errors independently.

### Review temporary outputs

The project caller can preview `operations.retire_intermediates(store, lifetimes)` on its known publications. For each request ID supply the artifact kind, whether its last use has finished and the complete list of remaining references. For example, `{"crop":{"kind":"intermediate","last_use_complete":true,"references":[]}}` declares a finished scratch output. Include open incidents, recovery inputs, citations, other jobs and deliverables among the references. Leave the lifetime unknown when coverage is incomplete. An output candidate `.eng-sk-<claim>.pending` of an ended run needs no preview: `recover`, `resume` and `cancel` of its request remove it.

Read the eligible paths, byte counts and exact approval records. Only pass specific records in `authorized` when project cleanup authority covers those exact outputs. This separate call removes only verified, newly created, singly linked temporary JSON outputs for the same project, actor and session after checking their target, method revision, file identity and digest. A changed output requires a new review. Ordinary execution and preview preserve the files.

In `workflow-usage`, inspect `operations.without_host_request` for operations without a matching host request in the selected events. This includes direct operations. Inspect `failures_without_direct_recovery` for failure events without a direct verified retry. An indirect recovery can still resolve the task. Reconcile the entire shared goal revision map before crediting recovery or combining durations. Inspect `invalid_retry_events` and correct the caller's event links before retrying.

Workflow usage counts unique timed attempts separately from recorded transitions. Status and caller counts describe transitions. A direct verification records the comparison status and a digest of its evidence locator. The operation retains the original locator. A verified retry must match the failed target, caller, request, operation and revisions.

### Verify the requested effect

Declare the affected occurrence, artifact revision and required properties before the operation. For example, an insertion at revision `R1` must preserve the mounting face and produce no collision.

```json
{
  "target": "bracket-4",
  "artifact_revision": "R1",
  "checks": {"inserted": true, "collision": false, "mount.face": "A"}
}
```

Include this object as `expected_effect` in the authorized CAD effect. Supply the original effect ID, target and payload digest with the stage result. Set `result_digest` to the digest of the following `observed_effect` object using `harness.state.digest`.

```json
{
  "target": "bracket-4",
  "artifact_revision": "R1",
  "values": {"inserted": true, "collision": false, "mount": {"face": "A"}},
  "evidence": "Editor readback 17, bracket-4"
}
```

`engineering_verdict` and `status` are separate fields: a stage can end with `status: "VERIFIED"` and `engineering_verdict: "FAIL"`. The launcher derives the verdict of a stage from the receipts of all its effects, in each order. One `FAIL` gives `FAIL`. `PASS` needs a `PASS` or `NOT_REQUIRED` from each effect. An effect without a verdict beside one with a verdict gives `OPEN`, and `verdict_missing` names the effect. When no effect states a verdict, the stage has none: `verdict_missing` names each effect, and `open_subjects` of a dependent request names the stage. The newest result of a stage replaces the earlier one. A dependent stage stops at a prerequisite with `FAIL`. It stops at `OPEN` only when the prerequisite sets `engineering_verdict_required`. In the other case it can start, and `open_subjects` names the open prerequisite.

The failure of one effect sets the request to `FAILED`. The receipts of the other effects stay `RECORDED`. `gap` names the first failed effect, and `effect_gaps` holds the cause of each one.

Check `effect_check` on the receipt. The journal records a failed job if the observation differs or lacks evidence, even when the editor reports success. Two equal quantities pass: `20` and `20.0`, or 5 kN written as an object with `value` and `unit` and 5000 N. `NO_EFFECT` names the requested and the observed value. `UNKNOWN` names a missing property, a value without a unit beside one with a unit, or a unit without a known conversion. `effects_without_value_check` names each effect whose authorization states no `expected_effect`: the receipt reports a success, and no value was compared. Inspect the failed property before authorizing a correction. A prior stage without a declared effect check records only its existing software checks.

An effect is open from its handoff until a receipt states its outcome. A lost response, the answer `UNKNOWN`, a cancellation and a withdrawal leave it open. Follow this procedure after a lost response:

1. Run `eng_sk status REQUEST_ID`. Each row of `open_effects` gives `handoff_id`, `target`, `expected` and `missing`, the fact that no record gives.
2. Read the target in its own program. `eng_sk resume REQUEST_ID` runs nothing and returns the same rows with exit code 1.
3. Send the reading with `eng_sk stage-result`: the original `handoff_id`, `target`, `payload_digest` and `effect_id`, and `observed_effect` when the effect declares `expected_effect`. A reading replaces the earlier answer `UNKNOWN`, and `earlier_receipts` keeps that answer. Each other recorded outcome is final.
4. When the target does not hold the effect, authorize a new request for it.

While an effect is open, `eng_sk stage-check` of another request on the same document or output file with an equal `payload_digest` returns `BLOCKED` with exit code 1 and the open row. The request stays `PENDING`, so the same command works after the reading. The launcher compares `document_id` or `output_target`, and `payload_digest`. Another `revision` or `source_digest` does not release the request, because the open effect can have changed it: read the present revision of the document. An effect on another document or output file, or with another payload, proceeds. The launcher does not find an equal action with another payload text. `FAILED` without an observation closes the effect, so read the target before a new authorization.

`uv run --offline --no-sync python -B benchmarks/interruption_recovery.py` in the source checkout shows a lost response and a stopped output with invented procedures.

For direct project work, supply the same `expected_effect` in the worklist item and the same `observed_effect` inside the report envelope’s `readback`. The report command compares them without writing to the journal. The owning operation can call `harness.operations.record_direct_result(store, item, observed, elapsed_s=seconds)` with its `request_id`, `operation` and unique `attempt_id`. Keep that attempt identity for a replay. On a new attempt pass the earlier failure event ID as `retry_of`. This function records the observation under the project capture policy. It grants no authority and starts no work.

For a managed goal use `kind: "effect"` on consequential completion checks. Supply an exact request ID, registered check ID and typed expected value. Declare units and protected properties in additional checks when applicable. Data delivery can continue to use a field presence check. The launcher validates every exact request reference when it records a goal and before each execution boundary. If active goals share one request, the launcher checks the request, input digest, operation, stage ID and every goal's scoped preference. An `ask` exception blocks the shared request regardless of exception order. A named `through_stage` endpoint must be in the recorded route, and it blocks stages after that endpoint. [Levels of a request](#levels-of-a-request) defines each level. A direct shared request runs once after all owners' constraints pass; that direct request does not start downstream requests. Each goal evaluates its own completion checks against the shared receipt; different expected observations remain separate results, and one goal's expected value does not replace another goal's condition. `eng_sk stage-check` refuses the handoff of an effect whose `output_target` is a file that another active goal protects by its digest. The other effects of the request proceed. Two spellings of one file, for example with another letter case or through a link, count as one file. The launcher checks preserved artifact digests before worker dispatch, after worker return and before publication. An unknown or mismatched output digest blocks only the affected write and leaves the target unchanged. A known output digest that matches every applicable preservation rule can proceed. Resume and recheck repeat the current-goal and artifact checks. An explicit `through_stage` exception also limits dependent requests before any receipt conflict exists; independent route branches remain eligible.

For shared work, the launcher rechecks each goal’s selected alternative, evidence and preserved artifact at the point of use. An excluded alternative blocks the shared request. A missing endpoint on another route cannot stop independent work. Correct the affected goal or restore its evidence before retrying. The launcher checks the selected jobs again before completion.

The incident log records a shared transition once with its `goal_revisions` map when capture runs. Use `eng_sk workflow-usage --goal-id GOAL_ID` for one goal. The report counts the transition for each owning goal and once in the project total. The sum of attempt durations includes overlap. It cannot measure elapsed wall time across concurrent workers.

## Compare engineering procedures

Send a version 1 [planning request](../contracts/engineering-plan.json) to `eng_sk plan` on standard input. Pass a project-relative JSON file as a positional argument to read an existing case. Use `/eng_sk_plan CASE.json` or `/eng_sk_plan JSON` in the project prompt hook. The installed wrapper accepts `eng_sk /eng_sk_plan` on standard input and `eng_sk /eng_sk_plan CASE.json`.

Supply procedure contracts with outputs and prerequisites. The planner builds candidate routes by tracing backward from the requested output. When a procedure declares `function`, `occurrence` or `interface`, the planner compares it with the requested context and excludes a mismatch with an `unavailable` reason. Procedure conditions can carry these same fields. Two condition values agree when their values and units agree: `20` agrees with `20.0`, and 5 kN written as an object with `value` and `unit` agrees with 5000 N. `functional_context.unread` names a condition value of another type. It also names a value of `conditions` that is no object, with its source, for example `procedures.dry-check`: the option stays available, and the plan reads no condition from it. Evidence for the same object at another condition stays beside the request: `functional_context.competing` and the reason of the recommendation name both values with their sources. A procedure whose `supported_purposes` names the requested purpose is an option. When a supplied route has the ID of a procedure, the plan shows the route, and `unavailable` names the procedure. A project review record adds the same required approval to each route for that output. For a free-text `/eng_sk_plan` prompt, use Engineering Discussion to identify the decision and evidence before calling the canonical planner. A report section with `kind: planning` accepts the same request under `data`. The output groups options by decision, scope and outcome. Each option records its method, protocol, evidence, approval rule, omitted work and stop condition. The planner records a cost only when the project supplies the amount, unit, comparison basis and applicable source. It proposes a revised route under the same ID when the edited stages meet the goal and prerequisites. When no route reaches the intended result and one test proposal applies, the recommendation reason states that gap and names the separate outcome. When no route reaches the intended result and a part of a chain is usable, `partial` gives one row for the chain. `usable` lists the stages that pass each check together with their prerequisites. `open` names each absent or refused stage with its reasons, and `waiting` lists the stages that need an open one. `partial` leaves out the review stage of `review` and authorizes no stage.

## Register a project procedure

`eng_sk_procedure find GOAL` searches the stored procedures by their goal: see [Find a procedure by its goal](procedure.md). An operator selects a Python helper and its direct dependencies in the project. The helper takes one JSON input file and prints one JSON object. The following fixture assumes `measure.py` returns the input length in the `result` field. The operator supplies the source, checks and regression observations. `harness/worker.py` states one sandbox policy and translates it for the host. A procedure reads its staged files, the Python libraries and the system libraries. The sandbox denies writes, reads of the content of other files, sockets, new processes, process inspection and signals to other processes. On Linux the translation requires Landlock, `setpriv` and `libseccomp.so.2`; its system call list names `fork` and `vfork` and does not name `clone`. On macOS the translation requires `/usr/bin/sandbox-exec`, a procedure reads only the kernel values of `SYSCTL_NAMES`, and a procedure can replace its process with the same interpreter inside the sandbox. On another system the launcher runs no procedure and the job stays retryable. `harness/worker.py` runs no entry when no sandbox restricts it. A staged revision records the host and the digest of `harness/worker.py`. Stage and check a procedure again after a change of one of them. Use reviewed code only.

```json
{"operation":"measure","role":"mechanical-engineer","entry":"measure.py","dependencies":[],"term":"length","source":"Fixture A, revision 1","owner":"author","conditions":{"unit":"mm"},"checks":["result"],"cases":[{"input":{"length":2},"expected":{"result":2}}]}
```

Save the contract as `contract.json`. Set `ROOT` to the package checkout and work in the project directory. Verify the complete file list, test criteria and candidate digest before activation. A reviewer supplies an identity independently of the author. The launcher records this operator attestation. The host must enforce reviewer identity.

```sh
eng_sk() { uv run --offline --no-sync --project "$ROOT" python -B "$ROOT/scripts/eng_sk.py" "$@"; }
eng_sk stage < contract.json
eng_sk activate measure "$REVISION" --reviewer "$REVIEWER"
echo '{"request_id":"m1","input":{"length":8},"conditions":{"unit":"mm"}}' | eng_sk execute measure
eng_sk status m1
eng_sk activate measure "$NEW" --previous "$REVISION" --reviewer "$REVIEWER"
eng_sk rollback measure "$REVISION" --previous "$NEW" --reviewer "$REVIEWER"
```

The operator can also run an existing knowledge-base procedure without a Python helper. The following fixture evaluates the readiness checklist in a read-only catalogue. The evaluator selects the exact revision by kind, scope and goal. The operator reads the result and the source locator. A checklist result grants no permission to change the project.

```sh
echo '{"facts":{"article":"fixture","plan_ref":"test plan","available":true,"procedure_approved":true}}' | eng_sk evaluate R-SEH-VERIFY-READY --revision 1 --snapshot nasa-base-03 --scope "product verification preparation"
```

Required evidence checks run before invocation and before publishing a project file. They compare the content of each record that the result depends on: the matches of `require_search` on their first page, the provisions of `evidence_requirements`, the claims of `investigation`, the pinned `resource`, and the records and coverage of `retrieval`. A new file time, a copy of the file or an unrelated record keeps the result. A requirement with `record_id` depends on this record: another match keeps the result, unless it contradicts the named record or its read fails. A refusal names each cause: `required knowledge changed: statement ID of KB: content`, `source state`, `no longer found` or `new match`. `source state` means that the text is equal and that `record_state` differs: another statement supersedes the record, its edition has a successor, or the applicability dates of its edition changed. A new request then runs its calculation again. Its result stays `VERIFIED` and usable, and `source_state` beside the result names each used record that has a later source: `kind`, `id`, `kb` and `superseded_by`, `replaced_by_editions` or a passed `edition_applicable_until`. The field is absent when the knowledge file states none. A match without `record_sha256` still needs the same file revision. `matching.source_revision` also refuses another file revision. A receipt of an earlier version, which pins the file, stays usable for its own request ID while its stored evidence is intact and shows equal content. A provision of such a receipt holds its text and no digest of its record. After any change of the file, the launcher cannot show that its scope, limits, kind and edition are equal, and refuses with `the earlier receipt holds no digest of the record`. Send the request with a new request ID. A new request with evidence runs its calculation one more time after this earlier version. A contract that names no required evidence gives its result also without a knowledge source: `evidence_status` is then `UNKNOWN`, and `catalog_gaps` names the source and the setting `data_root`. An empty `aliases` list starts no lookup and gives `NOT_REQUIRED`. A missing operation returns the unresolved inputs, candidate scripts and knowledge gaps. The same operation and conditions across requests trigger a repetition count. Use the existing contract and stage a change only for missing behavior.

### Required evidence searches and recovery

Set `term`, `exact_aliases`, `related_terms` and any authored synonyms on the applicable entry in `evidence_requirements`. Use a singular `synonym` for one entry, a `synonyms` array for several entries, or both. This example shows the terminology fields of one requirement.

```json
{
  "term": "drive unit",
  "synonym": {"term": "actuator", "pin": {"id": "terms", "revision": 2, "locator": "Section 1"}},
  "synonyms": [
    {"term": "drive assembly", "pin": {"id": "glossary"}},
    {"term": "drive module"}
  ]
}
```

The launcher reads the singular entry first and then reads the array in order. An absent field or an empty array supplies no terms. Each entry needs usable text in `term`. An unusable term or malformed collection opens a search gap at its input path. Other terms and independent requirements still run. The optional `pin` can carry `id`, `revision`, `sha256` and `locator`. The launcher keeps each source object and lists missing or invalid fields in `synonym_metadata_notices`. Missing optional metadata leaves search coverage and evidence status unchanged.

The launcher searches the exact record ID, authored aliases, related terms and synonyms before phrase comparison. Phrase comparison searches each distinct applicable primary term, exact alias, related term and synonym. A named investigation that verifies its requested record can use the direct path when no comparison or required bibliography calls for broader search. An explicitly pinned resource uses its exact identity and revision. The launcher checks any listed bibliography and keeps the catalogue selection in `alias_map` separate from `exact_aliases`.

Each applicable provision records its term, mode and source associations in `matched_terms`. The launcher reads a matched provision once per requirement and keeps distinct record revisions. For each synonym, `synonym_pins` gives the distinct supplied source objects in input order or an empty array. `synonym_pin` also gives the source when exactly one object exists. The search shows `pinned-synonym` for a synonym with an ID, a revision or hash, and a locator. The launcher verifies each provision against its own source and applicability criteria before comparing claims.

A receipt gives `contradiction_coverage: COMPLETE` when every applicable search and evidence check finishes. An incomplete receipt gives `OPEN` and names the affected terms, query arguments, source revision, reason and recovery in `phases_incomplete` or `phases_not_run`. An applicable contradiction gives `CONFLICT` even with open coverage. Other incomplete searches give `UNKNOWN`. A complete lookup that finds no eligible provision gives `ABSENT`.

Run the authorized preparation again to recover a blocked lookup. The launcher checks the current project, operator, session, request, procedure revision, full contract, receipt integrity, source access and evidence pins before it reuses a saved query. It gives the first actionable recovery in `next_lookup` and records each resumable query in `searches`. Each query keeps its own snapshot, offset and reply budget. The launcher restarts a query at its first page when its saved snapshot changes and retains results from independent sources. When an earlier receipt lacks the necessary query proof or a changed contract prevents reuse, the launcher runs the unproven queries. Independent gaps remain available for a later retry.

Declared read-only calculations reuse a verified result only when the current request and candidate receipt have the same project, operator, session, operation, scope, input, evidence digest, method revision, policy revision, conditions, route identity and dependency pins. Only a calculation that passed staging with `purpose: "shared"` can serve different purposes. The launcher filters different request bases before checking the candidate's full contract and artifact. A published output receipt records its owner, explicit purpose when supplied, method revision, dependency pins, encoded byte size and retention class. Paths under `_local/` receive `durable`; paths under `tmp/` receive `temporary`; other paths receive `unknown`. A write skips candidate staging only when the exact authorized path, authorized output digest, current bytes and previous digest all match. The launcher retains dependency pins in the receipt and does not delete the destination.

Use a project binding to select the project knowledge sources. The operation reads the router and catalogue before invoking the helper. Optional `aliases` selects sources. Set `require_search` to true for a required complete match or supply `resource` with `kb`, `id`, `rev`, `snapshot` for a required evaluation against input `facts`. The caller can pin `require_input` fields by dot path. The launcher compares expected fixture values exactly or checks a range with `minimum`, `maximum` and `source`. Use the source’s own units and rule. Production `checks` verify returned fields. The discipline procedure owns the engineering verdict. Missing implementations return a gap, lookup and repetition count. The operator reviews code changes separately.

`execute dependency-expansion` dispatches the registered read-only `catalog impact` operation when input supplies `kb`, `kind`, `id` and `revision`. Add `snapshot` only when continuing an earlier impact page; the first page omits it. `execute compatibility` dispatches the pinned resource evaluation when input supplies `kb`, `id`, `revision`, `snapshot`, `scope` and `facts`. The launcher selects these entry points after policy checks, passes explicit pins and facts to the registered operation, and does not infer missing arguments or run a generic search. Search preparation returns its existing catalogue result without repeating the search.

`execute plan` runs `eng_sk plan` on the planning case in `input`. `execute report` runs `eng_sk report` on the report request in `input`. `execute prepare` runs `eng_sk prepare` on `input` with the fields `operation` and `request`, and it requires an active procedure for that operation. Each command keeps its own checks. These three operations accept only `request_id` and `input`. A missing input, a missing procedure or a disabled skill returns `BLOCKED` with the cause in `gap` and the recovery in `next`.

`prepare` for a registered command returns `AVAILABLE`, runs nothing and queues no job for the request ID. Run `eng_sk execute OPERATION` with the same request in the terminal. The MCP tools `eng_sk_execute` and `eng_sk_resume` return `BLOCKED` with `prepared job unavailable` and the next command for an ID without a queued job. For a `BLOCKED` job they return the recorded `gap` and next action and run nothing. A goal that references a registered command names that command in `blockers` and continues its independent requests.

An operation contract can add `retrieval` with `subject`, `scope`, and optional arrays `subject_aliases`, `decision_terms`, `kinds` and `project_indexes`. Each project index names a Markdown file relative to the project root. Add project-language section names with `procedure_headings` and `reference_headings`. For example, `"procedure_headings": ["Procédures"]` includes French procedure headings. The search reads the numbered lines of a section as steps when its nearest deciding heading holds "procedure", "workflow", "protocol", "work order", "steps", "instructions", "mode opératoire" or "stage" with a number, or a label of `procedure_headings`. Accents have no effect on these words. A heading with "reference", "input", "source" or "basis" alone marks a reference. A document gets the list `notices` in three cases: a heading holds words of both groups and its lines count as steps, matching numbered lines stand under a heading that names no procedure, or the search did not read a linked page because the line names no word of the subject or of the decision. A notice gives the locator, the reason, and the heading with its lines or the link. It does not change `coverage_complete`. `eng_sk_procedure inspect` lists each notice under `project_notices`. The caller follows relevant links and checks each file and section once. Keep source content and any indexed paraphrase separate. Project passages use numbered steps in a procedure document or section. Heading anchors include nested sections. Line anchors such as `#L10-L14` include both endpoints. A missing anchor produces a retrieval gap. Catalogue matches need an active revision, a cited procedure with steps or checklist items, and a passing applicability decision. The harness keeps missing facts and unmodeled constraints in the selection result. For a missing operation, the input can supply the same `retrieval` object for discovery. Use `require_method: true` in the contract when a stage needs an applicable method. Set `retrieval.require_full_coverage: true` for an exhaustive claim. The evidence reports the queries, inspected pages, applicability, document digests and gaps. `require_search` retains its existing search completion check.

For example, “Audit rack 4 again and propose fixes. Leave the model unchanged.” requests local review and preserves the edit restriction. The hook gives the prior tasks on the same object, also from another operation. Treat every similar title as a lead. Check its original scope, revision and permissions before reuse. When a hook reaches its byte limit, `more_references` is `true`, `recall_total` gives the count and `recall_next` gives the command that reaches every further reference. The hook cannot infer a decision reason from a match.

A direct `hook` event may provide `task_context` with an earlier `discipline` profile ID, `subject` and `revision`. The hook uses task context for continuation and gives priority to a discipline named in the current request. A standalone archive request returns instructions for local retrieval. The hook supplies instructions and leaves retrieval to Knowledge Search. A role-only request keeps the wait mode.

Use `prepare OPERATION` instead of `execute OPERATION` to queue a job. Only the operator can supply input and an optional project-relative JSON `output_path` plus `previous_digest` for an existing file. A changed policy or source can require a new request ID. The launcher retains earlier revisions for pinned jobs. A job stores `route_digest`, and the journal keeps the text of each route one time in `route_texts`. A job of an earlier version holds its route text and stays usable. A package update can change the text of a route. A verified result stays usable then, because no procedure reads the route. A prepared request gives `route changed` with the path of each changed skill or profile file: send it with a new request ID.

A run stores its process in `runner_process` and holds a lock on its claim until it ends. A reply for a `CLAIMED` request gives `claim_state`: `RUNNING` while the process works, `ENDED` after its end, and `UNKNOWN` for a claim of an earlier version, which names no process. `available_commands` lists the commands that apply.

- `recover ID` sets the claim of an ended process to `INTERRUPTED`, and `resume ID` then runs the request again. When the ended run prepared its output file, `resume ID` finishes this output without a second run. For a running process it changes nothing and names the process. `recover ID --force` ends that claim and, in about one second, the running procedure. The replaced run then returns `INTERRUPTED` with `current: false`. An output that it already had goes to the quarantine list.
- `cancel ID` ends a waiting, failed, interrupted, quarantined or conflicting request, and a claim whose process ended. For a running process it ends the procedure in about one second: the run reads the journal again after each change of the file. A governed request keeps `CLAIMED` with `cancel_requested` until that end, and then gets `CANCELLED`. When an ended run already replaced its output file, `published_output` names the file with both digests, and the file stays. `removed_candidate` names an unpublished output file that the command removed.

For a request with a prepared output, `status`, `recover`, `resume` and `cancel` give `output_reading`: `target`, `state`, `expected_digest`, `previous_digest`, `found_digest`, `prepared_file` and `reason`. `resume` finishes the request in the states `PUBLISHED` and `READY`. In the other states it writes nothing and returns `INTERRUPTED` with the cause and exit code 1.

- `PUBLISHED`: the file holds the output, also as a copy with equal bytes. The launcher never removes such a copy as an intermediate file.
- `READY`: the file has its earlier state, and the prepared file is complete.
- `CHANGED`: the file holds other content. `ABSENT`: the file does not exist. `reason` states if the request published its output, or that no record gives this fact.
- `UNKNOWN`: the launcher cannot read the file. `reason` gives the cause.

Give the file the content of `expected_digest` and run `resume`, or cancel the request and prepare a new one with the digest of the present file as `previous_digest`. While `prepared_file` is `COMPLETE`, `resume` also accepts the earlier state of the file.

The contract field `timeout_s` sets the time limit of one run in seconds. The default is 600, and `null` gives no limit. The job keeps the text that the procedure writes to standard error in `procedure_messages`, also after a verified result. The contract field `message_limit` sets its size in bytes. The default is 655,360, and `null` keeps the complete text. The contract field `output_limit` sets the largest standard output of one run in bytes. The default is 671,088,640, and `null` gives no limit. The launcher ends a run above the limit, and the failure gives the size and the limit. The launcher keeps both texts in temporary files, so a large text takes disk space and no memory of the launcher until the launcher reads a result within the limit. The memory and the processor time of a procedure have no limit: `timeout_s` is their only bound. When the sandbox does not start, or a signal ends the procedure, the failure names the host and not the procedure, and `eng_sk resume ID` runs the procedure again. A change of `harness/worker.py` changes the execution host: `eng_sk stage` and `eng_sk activate` then register each project procedure again. An output with two values for one field gives `FAILED`, and `duplicate_fields` and `rejected_output` keep both values.

### Protections of a run

`isolation` in the record of a request names the sandbox program that ran its procedure: `sandbox-exec` on macOS or `setpriv` on Linux. A record without this field states nothing about the isolation: the procedure did not start, the request reused a result, or an earlier version ran it. The procedure sandbox has no switch.

| Protection | Enforced by | Test |
|---|---|---|
| A procedure writes no file, reads its staged files and the libraries only, and has no network and no access to other processes | operating system | macOS: `tests/test_harness.py` and `tests/test_host_isolation.py`. Linux: the tests compare the arguments, and the same modules test the effects on a Linux host with `setpriv` |
| A procedure starts no other process | operating system | macOS: the same tests. Linux denies another program and does not deny a copy of the process with the system call `clone` |
| No procedure runs without its sandbox | this program | `tests/test_harness.py`, `tests/test_host_isolation.py` |
| The procedure ends, and its folder goes, at the time limit, after a cancellation and with the launcher, also after SIGKILL | this program: a guard process in its own session | `tests/test_host_isolation.py` |
| A write of an output file needs the path, the previous digest and, for a governed request, the authorization. A level of freedom does not replace the authorization | this program, before the run and again before the write | `tests/test_functional_guards.py`, `tests/test_host_isolation.py` |
| A patch test of the improvement loop writes its disposable tree only. A patch test of DreamOn runs in the project and writes no project file | operating system. The option `--no-sandbox` turns it off in the improvement loop | `tests/test_loop_test_sandbox.py` |
| A `json-command` adapter gets an empty home, its own folder and a check of its digest | this program. The adapter has the file and network access of the user | no isolation, so no test of one |
| A bound runtime runs in Pi after an approval of exactly its files | this program | `tests/test_pi_execution.py` |
| The tools `bash`, `edit` and `write` of Pi | nothing: they have the access of the user, also to the journal and to the commands of the operator | none |
| Instructions in `AGENTS.md`, in a skill and in the context of the prompt hook | advice only | none |

A denial of the sandbox gives `FAILED`. `gap` names the resource, the rule and the action, `denied` holds the same facts in `resource`, `access`, `rule`, `enforced_by` and `action`, and `procedure_messages` keeps the complete messages. `resource` is `null` when the messages do not name it. `access` is `write`, `open`, `network`, `program` or `unknown`. `open` stands for a file outside the files of the procedure: the messages do not tell a read from a write. An equal denial of the file system has the same error number and gets the same text. The launcher reads the denial from the last error of the messages. It also reads each failed lookup of a host name as a denial of the network, and the error `unable to open database file` of SQLite as a denial of a file. `resource` is then `the network` or `a database file of SQLite`. An error that the procedure raises with `raise ... from error`, or whose text holds the text of the denial, is the same denial.

The launcher does not see a denial in these cases, and the failure or the result is then the one of the procedure:

- The procedure catches the error and ends normally.
- The procedure catches the error and raises an error without the denial in its text and without `from error`.
- Another text follows the last error, for example a note of `add_note` or a text of `sys.exit` after a printed traceback.
- A library gives an error without a denial, for example `os.system` with a return code, `asyncio` with an `AttributeError`, or SQLite with `attempt to write a readonly database`.

A write refused with `stale output approval` ends this request only. `gap` names the file, its state and the `previous_digest` of a new request.

The guard has two limits. A stop of the computer leaves the folder of the run. On Linux, a process that a procedure copies with `clone` and that starts its own session stays after the end of the procedure.

`uv run --offline --no-sync python -B benchmarks/host_isolation.py` in the source checkout shows these cases with an invented procedure.

## Optional model dispatch

A governed request needs the prepared job's `stage_ref`, `request_id` and `evidence_digest` and the authorized `cad_request_id`. The authorization pins the same `cad_request_id` and `dispatch_exception`. The request supplies that object under `exception` with `kind`, `trigger`, `deterministic_failure` and `scope`. The governed tasks are `vision` with `image-region` and `procedure` with `passage-extraction`. The journal distinguishes reservations, handoffs, confirmed calls, uncertain sends and charges. A provider charge needs its receipt reference. Restore an uncertain attempt using its original ID and receipt evidence. `eng_sk status` gives such an attempt under `open_effects`. After a receipt with `no_effect: true`, `eng_sk dispatch --resume` sends the same request one more time.

Only an explicit dispatch command with a deployment ID sends model input. A service failure stops that route. The operator must select any alternative. The caller first checks the code route. The permitted task names describe classification, procedure extraction, selection, development, diagnosis, repetition analysis, review, drawing analysis, improvement, benchmark, CAD or vision work. The launcher prints the notice on stderr before invoking the service. It sends the input field, model identity, request metadata and output limit using the adapter contract. It never inherits a chat model. Keep model work off for direct script execution.

Use `control '/eng_sk_providers add' --record` with a JSON record on standard input. Repeat for services and models. Without `--record`, the command prints the form: `required` names each required field, `types` gives its type, and `conditional` names a field that one protocol or location needs. A refusal names all absent required fields. Registrations start disabled. `control '/eng_sk_models update ID' --record` changes the fields of the JSON record only, and `null` removes a field. The changed entry starts disabled. `/eng_sk_models remove ID` deletes the entry. Both commands exist for providers and services too, and `remove` names the entries that depend on the removed one. `/eng_sk_routing` gives `service missing` or `provider missing` for them. The following three lines represent separate fixture records for an operator-controlled local service.

```jsonl
{"id":"local-lab","protocol":"json-http"}
{"id":"node1","provider":"local-lab","endpoint":"http://127.0.0.1:8080/infer","location":"local","forwarding":false,"trust":"owner-local","available":true}
{"id":"review-a","service":"node1","name":"Lab/Model:A","revision":"R1","tasks":["review"],"data_classes":["public"],"modalities":["text"],"max_input_bytes":4096,"max_output_tokens":256,"qualification":"fixture-only","billing":"fixture-units","priority":1}
```

The `json-http` and `json-command` adapters expect `result` and optional `actual_model`, `usage`, `charge`, `billing` and `provider_request_id`. The `chat-completions` adapter uses an explicit compatible endpoint. The `codex` adapter selects the model in an isolated ephemeral process. Command adapters require an absolute executable endpoint and `executable_sha256`. Commands run with an empty temporary home. Use an operator-supplied gateway for service authentication. The launcher stores no keys and reads no account credentials. An old service record can hold `credential_ref`. The field has no effect, and the service list and `/eng_sk_routing` say so. Service owners must verify forwarding and location.

After enabling each parent and the deployment, and explicitly enabling model calls, the operator can supply this request on stdin to `dispatch`.

```json
{"request_id":"review-1","task":"review","purpose":"locate unmatched inputs","output":"findings","data_class":"public","input":"Fixture text","deployment":"review-a"}
```

Add `research_scope` for web research. The attempt records the VPN setting in `vpn`, and the setting holds no request. Use `budget` with a JSON map of billing units to integer ceilings. A deployment needs a provider-enforced maximum charge in those units for a ceiling. Use `verified_cost` for measured cost per verified task and `priority` to compare different units. Unknown consumption remains unknown. The launcher records only attempts it sees. Include parent usage separately when evaluating a full workflow.

Replaying a request ID returns its journal record. After a timeout, obtain the provider receipt before `reconcile`. Supply `attempt_id`, `receipt` and `no_effect:true` only when the provider confirms zero effects. Otherwise supply the confirmed integer `charge` and `billing`. Use `dispatch --resume` for a held request. For a completed response, reconcile with `result_digest` and a boolean `verified` after checking the result.

Financial reconciliation and result verification can use separate receipts in either order. Include the same attempt ID in both. The launcher retains one charge, releases that reservation and rejects conflicting amounts. The usage report groups attempts by task, billing unit and rate version. It withholds the per-result cost for pending attempts or unknown charges. The HTTP and command adapters stop at 8 MiB for CAD and other text tasks or 64 MiB for vision. They discard oversized output before adding it to the journal. Confirm provider effects before retrying.

The `chat-completions` adapter records the `finish_reason` of the provider. `complete` is `true` for `stop`, `false` for `length` and `content_filter`, and `null` for another or an absent reason. The status stays `RESULT` with the received text, and `notice` states the reason. The usage report counts the attempts with `complete: false` under `incomplete_answers`. The other adapters can return `finish_reason` too. An attempt of the `codex` adapter has none of these fields.

A call with an unknown result disables its deployment, because the provider can have done the work. The attempt then holds `deployment_disabled`, the `reason` of the failure and a `notice` with the command that enables the deployment. A stop order gives `UNKNOWN` with `cancelled: true` and leaves the deployment enabled. An attempt of the `codex` adapter keeps its record without these fields, and each unknown result disables its deployment.

The `timeout` of a service covers the complete call: connection, header and body. A stop order ends an HTTP call in about 0.25 s, and during the connection at the latest at the `timeout`. For `json-command`, the end of the call by a stop order, the `timeout` or an oversized output also ends each child process of the program. A child that starts its own session continues.

## Decision between options

`eng_sk plan` accepts a request with the single field `question` and weighs its options. `question_type` is `design`, `value` or `cause`. A claim names its option, its side (`for` or `against`), its criterion and its `evidence_id`. The result states:

- the recommendation with its reasons, the reasons against it and the condition that changes it, or no recommendation and what the decision needs
- the options that stay close, and each excluded option with the claim or the test that excludes it
- the claims that disagree on one stated basis, and the absent evidence
- `different_conditions`: the values that differ and stand on different stated `conditions`, `scope` or `datum`, each with its basis. These values are no contradiction.
- `no_option_left`: for each option, the constraint or the test that excludes it with its claims, when no option stays open
- `missing`: each absent input as `field`, `id` and the part of the result that it `affects`
- for a cause, the next test that separates the open causes

A claim can state its `origin` and its `source`. `origin` is one kind: `observation`, `measurement`, `assumption`, `calculation`, `inference`, `rationale`, `recommendation`, `owner_decision`, `effect`, `source`, `quotation`, `paraphrase` or `translation`. `source` holds `title`, `issuer` or `author`, `edition`, `revision`, `locator`, `document_id`, `sha256` and `derived_from`. For each option, `support` states the claims of each kind in `kinds`. `independent_sources` counts each original publication once: two editions, two revisions or a copy give no second source, and `repeated` names them with the reasons. An assumption, inference, rationale, recommendation, calculation or owner decision counts as no source. `lineage_unknown` lists the evidence IDs without a publication, and each of these IDs counts as one source. A `source` in another form, such as a text, names no publication. A group in `repeated` with `uncertain: true` holds records that can be different publications: [Report a multi-source investigation](reporting.md#report-a-multi-source-investigation) gives the cases. `kind_unknown` lists the claims whose `origin` is outside the list. Each of them counts as a source, also when its text means an assumption: write `assumption` for an assumption.

An absent input keeps its place in the result, and no value replaces it. A criterion without `direction` ranks no option. A criterion without `kind` ranks as a goal, and a claim against it leaves its option undecided. A goal without `weight` beside goals with a weight can have each weight. A claim without `uncertainty` takes part with its stated value, and the reason says so. An absent `question_type` stays `null`. A selected option without a claim on a constraint stays selected, and the reason names the constraint. `next_test` uses `risk` and `cost` only between two tests that state the value. When an absent value leaves a tie, `test_id` is `null` and `equal_tests` names the tests.

An option without evidence stays open. Two sources that give two values widen the range of the option, and `conflict_effect` states the recommendation for each value. A claim that `attacks` another claim defeats it only with `confirmed_by: "owner"`. Else both stay. An observation with the origin `assumption` excludes no cause. `without_proposals` states the result without each weight and grade that lacks `set_by: "owner"`. An option leads when it is worse on no permitted weighting and its advantage is above `margin` (default 0.05 on a score from 0 to 1). The system recommends and the owner decides.

`eng_sk decide` records the choice through the confirmation on `/dev/tty`. The record of the action `select_option` holds `event_id`, `question` with an `id`, `option_id`, `reasons`, and optionally `rejected` (option ID to reason), `expected_outcome` and `previous_decision_id` of the current choice for this question. The owner can choose each option. The journal keeps the question, every option and claim, the recommendation, its difference from the choice and the owner rules that can apply at that time. Two objects can use the same question `id`: each object keeps its own current choice. A later change of a case file changes none of them.

Diagnosis uses the test ID, result, origin and evidence ID of each observation. An assumption cannot exclude a cause. A single route with a contrary or disputed constraint still requires resolution.

`expected_outcome` holds `quantity`, `value`, `unit`, `direction` (`at_least`, `at_most` or `equal`) and optionally `uncertainty` and `check_by`. The action `outcome` holds `event_id`, `decision_event_id`, `observed` (quantity, value, unit, uncertainty and any declared scope, conditions or datum) and `evidence_id`. The result is `met`, `not_met` or `unknown`. `flags` states the result word, the completeness of the information with each missing item, and the validity of each source on the date of the question. An `as_of` that is no ISO date changes no result: `missing` names the date with its text. `not_met` marks the choice `reopen` and changes nothing else. The recall of a later task on the same `object` lists the choice and its state for the same user. These records grant no stage authority.

## Levels of a request

The level of the owner decides when the launcher waits. The most restrictive level comes first:

- `stop`: the launcher does not run the request.
- `ask`: the launcher does not run the request before a decision of the owner. For a field, the launcher computes the result, shows the value and publishes nothing.
- `draft`: the launcher computes the result and keeps it in the journal. It writes no output file, records no stage result and starts no effect of another program and no model request.
- `through_stage`: the launcher runs the exact request and starts no dependent stage after the endpoint. Without `endpoint_stage_id` the endpoint is the stage of the request, and the recorded decision names the absent field in `notices`.
- `to_goal`: the launcher continues to the completion checks of the goal. The report of the goal repeats each open point of the earlier requests in `warnings`.

An owner preference `stop` or `ask` holds against each exception. In the other cases the preference or the exception whose scope has more names decides. The value of the goal applies when no preference and no exception matches. `inherit` states no level. Without a stated level, `through_stage` applies. A preference also applies to a request that no goal names. When several goals name one request, the most restrictive level applies. A preference belongs to the actor and the session that record it.

Each reply of `execute` and `resume` gives `level` and `level_set_by`. `level_set_by` holds `by: "user"` with the reference of the record, or `by: "default"`. When a level stops a request, the reply has `status: "BLOCKED"`, and `blockers` names each goal, its level and the reason. The stored request does not change. When the result has open points and the level is not `to_goal`, `open_points` lists them. A level never replaces the authorization of a write.

The levels also hold a model request of `eng_sk dispatch`. With `stop`, `ask` or `draft`, the launcher sends nothing, and the reply has `status: "BLOCKED"` with the level and the reason. When the level changes between the disclosure and the call, the attempt stays `HELD`. The journal keeps one decision record for each level that holds a request, also for a request that no goal names.

A computed result that waits for the owner has `technical_status: "VERIFIED"`, the value in `result` and the open point in `gap`. Its `status` is `CONFLICT` when two receipts disagree and `INTERRUPTED` in the other cases. With `INTERRUPTED` and `technical_status: "VERIFIED"` the exit code is 0 and `isError` is false, because the reply holds the result. `CONFLICT` gives exit code 1. After the decision, `eng_sk execute` with the same request or `eng_sk resume REQUEST_ID` finishes the kept result without a second run of the procedure. A record of an earlier version with another status word stays readable, and the reply uses the present words.

## Receipt conflict notices and decisions

Every conflict response carries `receipt_conflict` and a readable `conflict_notice`. The notice names the conflict ID, request ID, competing outcomes and receipt IDs, selected outcome or unresolved decision, governing rule, work state and correction route. CLI JSON retains the full fields; CLI prints the readable notice to standard error. MCP includes the notice in text and structured content for compact and full replies. `eng_sk report --view markdown` appends the notice after rendered sections, regardless of report field visibility or reference limits. `eng_sk status REQUEST_ID --detail task` returns the complete current projection and decision history reference. A read-only status call does not persist a newly observed conflict.

Use the local menu’s `conflicts` action for owner decisions. A pasted decision record requires confirmation before the menu records it. Direct `eng_sk decide` owner records also require confirmation on `/dev/tty`; the command fails closed when no local terminal is available. Stage decisions keep their existing path. A conflict decision record uses `event_id`, `action`, `conflict_id`, `comparison_fingerprint` and `previous_decision_id`. `action` can be `select`, `correct`, `limit`, `require_decision`, `withdraw` or `acknowledge`. `select` accepts an eligible source ID or outcome digest in `selection`. The status task supplies the current fingerprint and alternatives. Set `previous_decision_id` to the current decision event ID, or `null` when no active decision exists. `acknowledge` clears only the menu reminder; it does not select or resolve an outcome.

Example selection record (replace the IDs with values from task detail):

```json
{"event_id":"owner-choice-02","action":"select","conflict_id":"conflict-0123456789abcdef01234567","comparison_fingerprint":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","previous_decision_id":null,"selection":"receipt-east"}
```

An owner preference record uses `action: "preference"`, a `preference` value from `stop`, `ask`, `draft`, `through_stage`, `to_goal` or `inherit`, and a nonempty exact `scope` map using `request_id`, `object_id`, `stage_id`, `field` or `goal_id`. A `through_stage` preference, limit, goal or goal exception can name `endpoint_stage_id` in the recorded route. The continuation follows only route prerequisites through that endpoint. Dependent outputs and dependent writes wait for the resolution, and unrelated route branches continue. An unlinked request does not inherit permission from another stage. A goal record uses `action: "goal"`, `event_id`, `owner_instruction_ref`, `previous_goal_revision` and `goal`. The `goal` object requires `goal_id`, `project`, `route_revision`, `artifact_revision`, `completion_criterion`, `targets`, `completion_checks`, `permitted_operations`, `request_refs`, `exceptions` and `owner_instruction_ref`. Every request reference requires exact `request_id`, repository-relative `path`, `operation`, 64-character lowercase SHA-256 `input_digest` and `request_digest`; the operation must appear in `permitted_operations`. Targets and completion checks each require an `id`. Goal preference values match owner preference values. An exception names at least one of `object_id`, `stage_id`, `field` or `request_id` and a preference.

See [functional evidence](functional-evidence.md) for scoped research and recovery.

See [shared request results](shared-goal-results.md) for per-goal checks and recovery.

A completion check may include `expected` with a JSON string, number, Boolean, array or object. The continuation compares the typed value at `check_id` in the verified result with `expected`; `false` differs from `true`, and `0` differs from `false`. `2` equals `2.0`, and 5 kN equals 5000 N. A missing or unknown unit keeps the check `PENDING` with the reason. A check without `expected` keeps the legacy recorded-field presence behavior: its row has `checked: "presence"` and the `actual` value, and `unchecked_values` of `goal_summary` names it. The result view reports actual value, expected value and a reason when a typed comparison fails. A failed check blocks route stages that depend on its request stage. Independent stages continue under their own recorded authority.
For an active local goal with `preference: "to_goal"`, continuation may call preparation once more for a blocked request when its receipt contains an integrity-checked `search_kbs` page cursor and exact next lookup. Preparation validates the existing source revision and snapshot before reading the next page. A denied source, explicit stop, changed cursor or unchanged receipt does not trigger a retry. This path does not resume an interrupted execution; use the request's explicit `resume` command for that authority.

Example goal record shape (digests abbreviated here for readability; actual records require 64 lowercase hexadecimal characters):

```json
{"event_id":"owner-goal-01","action":"goal","owner_instruction_ref":"operator:layout-goal","previous_goal_revision":null,"goal":{"goal_id":"layout-goal","project":"project-key","route_revision":"route-7","artifact_revision":"artifact-3","completion_criterion":"All listed outputs pass their checks","targets":[{"id":"layout-output","request_id":"layout-job"}],"completion_checks":[{"id":"layout-check","request_id":"layout-job","check_id":"result","expected":true}],"permitted_operations":["layout-conversion"],"request_refs":[{"request_id":"layout-job","path":"requests/layout-job.json","operation":"layout-conversion","input_digest":"<64 lowercase hex characters>","request_digest":"<64 lowercase hex characters>"}],"exceptions":[],"preference":"to_goal","owner_instruction_ref":"operator:layout-goal"}}
```

A goal can include `decision_choices` to select one request from an exact pair. Add both request IDs to `request_refs`; each needs its own full request and input digests.

```json
{"id":"entrance-choice","request_ids":["layout-east","layout-west"],"field":"entrance.side","value":"east","evidence":[{"kind":"project","path":"requirements/layout.json","sha256":"0000000000000000000000000000000000000000000000000000000000000000","field":"entrance.side","value":"east"}]}
```

The operator menu lists unresolved and unacknowledged conflicts, active delegated goals and active plus historical project rules. It prints each conflict's task-detail command and describes the local decision-record actions. Acknowledgment hides only the reminder; reports and decision history retain the conflict. Rule approval records require the project, domain, operation, field, purpose, conditions, exclusions, source priority, continuation limit, owner, rationale, revision and expiry. A later approval must use a higher revision.

## Upgrade existing callers

The operator selects a deployment ID for each caller. Existing registrations stay disabled until the operator enables each level. The launcher prints a disclosure for each new attempt. A repeated request ID reads the original journal entry.

- The benchmark reads `ENG_SK_BENCHMARK_DEPLOYMENT` from the process environment. Replace `AGENT_COMMAND` with a registered service qualified for task `benchmark`, data class `project` and text. A gateway returns one JSON object per role. The `--no-agents` option keeps the code-only measures available. The cost measure counts each attempt once and marks missing token counts `UNKNOWN`.
- The JavaScript improvement workflow requires explicit deployment IDs in `args.agents` for `level-1` through `level-4`. Its trusted host must bind `engSkDispatch(request)` to the launcher's `dispatch` command with the JSON request on stdin, visible stderr and the JSON receipt on stdout. The host must enforce separate permissions for tools and repository writes and supply a qualified task worker. An unmodified host without that binding returns `BLOCKED`. Use a new launch ID for a new run.
- CAD and language-based image callers provide `deployment`, `expected_endpoint` and `expected_model`. For chat completions they supply `input.messages` including the selected images. The adapter sends those multimodal messages with the registered token limit and returns the completion envelope. Use the registered gateway for credentials. Keep data class `project` and the required modality in the deployment’s qualification.

## Benchmark source identity

Benchmark scoring opens the original SQLite file in read-only mode. The same read transaction supplies the schema, all stored table rows, committed write-ahead log changes, graph export and code measurements. The result records the schema and logical row digests and the date of the assessment. The run profile identifies the original path. The reader closes its transaction on success or error. This route creates zero database copies.

Use `kb/benchmark.py rescore RUN_DIR` with the original input. For a moved or changed original supply `--source FILE` with the matching historical revision. A different schema or row digest leaves earlier scores intact. Preserve source revisions separately when historical replay requires them. The reader also supports existing run snapshots. Agent builds and synthetic control fixtures originate from source inputs.

## Run a task through Pi

The [Pi extension](../installers/multiclient/README.md#run-a-task-through-pi) attaches the action-service tools and prompt-hook context to a Pi session. A missing Pi action-service attachment describes that component; it does not establish that the normal `eng_sk` terminal route failed or give permission on the terminal route. The terminal route selects and verifies the project binding independently and still requires owner authorization and its existing checks. Four states stay separate, and no state follows from another one:

| State | Evidence |
|---|---|
| Queued | The extension recorded the prompt, or the session holds the user message. |
| Run completed | The last answer of the prompt has `stopReason: stop`. The exit code of Pi is no evidence: `--mode json` gives exit code 0 after a cut answer. |
| Agent settled | Pi emitted `agent_settled` after its automatic retry, compaction and queued-work processing stopped. `runs[].settled` records this state; `runs[].settled_aborted` records Pi's abort observation. Both are `null` without this event: the run still works, or the version of Pi has no such event. Pi `0.75.5` has none. |
| Session settled | Pi ended the session with no run and no waiting prompt. |
| Engineering outcome verified | The journal of the project gives `VERIFIED` for the request now. A text of the model and a reply in the session are no evidence. |

`python installers/multiclient/adapter/pi_view.py SESSION_FILE` shows these states for each prompt, with the instructions, the models, the calls and the cost. Run it in the project folder. It reads the session file and the journal, starts no service, writes no file and calls no model. A digest and a length stand in place of each prompt, each text before a call and each error text. The same holds for a tool name that the session did not offer and for a request ID that the journal does not give. `withheld.fields` names the fields. `--with-text` adds these texts for the reader at the terminal: keep that output out of shared files. The host startup receipt selects the journal scope. A named session reads that session only. Inherited fork work or inconsistent scope receipts leave its engineering outcome unknown. An undelivered context appears as a gap.

A Pi notice that the action-service attachment did not start reports that attachment's state, not the state of every `eng_sk` terminal route. A project-selected runtime still needs the required Pi-session approval before Pi attaches its action service. The normal terminal route independently selects and verifies the project binding; the attachment notice grants no terminal permission and the terminal route still checks owner authorization and existing controls. `calls[].purpose` holds the summary of the operation, and `calls[].reason` the text that the model gave before the call. `calls[].result` is `returned`, `refused` or `interrupted`. An interrupted call has an unknown effect: read the request before another call. The Pi adapter records `tool_completed` for every finalized Pi tool call with its call identifier, tool name, optional parent call identifier, error flag and duration. It stores no tool output in that receipt. The Pi `subagent-usage` extension appends each child assistant response through Pi `appendUsage`; `models` and `cost` include those entries with `endpoint: null` because the usage record carries no endpoint. `cost` holds the sums of the usage records of Pi, and `charge` uses the prices of its configuration. It is `null` without a record. `gaps` names each damaged line, each answer without a usage record, and the context compactions and branch summaries of Pi: Pi stores no count and no usage of their model requests, and `models` and `cost` leave them out.

## Project classifier activation

A verified project runtime has its own optional classifier socket. It shares the existing read-only trained-model cache at the matching classifier revision. The project binding checks the classifier code and bundled request example bytes before selecting its worker. Refreshing this classifier does not stop the shared worker of another package. Scoped evidence reads inspect the worker's code match before requesting a classification. A missing or mismatched worker leaves deterministic retrieval available. A separately authorized activation can warm the exact cached classifier, with both model parts verified and no training or download.

## Host limits

Build an isolated native marketplace with `uv run --offline --no-sync python -B installers/native/build.py codex DESTINATION --actions --prompt-hook`. The optional action server exposes inspection, execution, status, cancellation and resumption of operator-prepared jobs through MCP. The optional prompt hook parses direct commands and supplies routing context. Require a trusted host event for `UserPromptSubmit`. Treat model text, quoted controls and retrieved passages as input data. The Codex and Claude builders generate files. Actual host behavior requires an installed-client test. ChatGPT web can consume a turn before any tool call. Use the launcher directly for pre-chat control. Reload changed host registrations in the client. A compatible procedure activation takes effect on the next new request.

The project log of `skills/verified-improvement/logbook.py` stays usable after a process stop during a write. Such a stop can leave a `.pending-` file, a payload file or a disposable copy that no record refers to. The store keeps each one, `status` lists it under `leftovers`, and later commands continue. A stop during `init` can leave a folder without `state.json`: each command refuses this folder, and `init` needs another folder. A payload file whose name differs from its content digest, or any other unknown file, stops each command.

The log keeps two functions apart. `compact` joins duplicates, groups equal causes, counts them and keeps the history of each defect with references to the originals. It needs no gzip file. `compress-closed` writes gzip files of the closed segments that `compact` has read, and it joins and counts nothing. `groups` gives one row for each cause, with the highest count first. Each reader (`compaction`, `improvement`, `status`, `sharing`) has its own pointer, and `pointers` shows how many entries wait for it. A stop during `compact` can leave a result file that `status` lists under `leftovers`; the next `compact` repeats the work and counts no entry twice. A damaged segment stops the compaction pointer at the first unreadable entry while `compact` processes later verified ranges. When a closed plain file and its valid registered archive contain different valid records, `compact` assigns the plain file a new segment number and keeps the archive references. For example, with archive `1` and active segment `2`, `compact` closes segment `2`, assigns the other plain records to segment `3` and opens segment `4`. Check `adoption.adopted` for the source and new number. Check `adoption.blocked` for any file that needs investigation. Preserve that file and repeat `compact` after resolving the reported cause. An absent or damaged result file stops nothing: `groups` reads the original entries, `damaged` names the file, and the next `compact` writes the result again. `near` lists groups with similar texts in pages, because one log can hold thousands of them. `preview` releases a closed segment when `compact` has read it and its gzip file holds the same bytes; `apply` removes it when no process holds it. Linux shows this with a file lease and macOS with `lsof`. Read items 13 to 15 of the section "Project-local log for skill development" in the [verified-improvement skill](../skills/verified-improvement/SKILL.md#project-local-log-for-skill-development).

The end of each manual `/eng_sk_dreamon run` archives the project log. DreamOn compresses each closed segment that `compact` has read, checks the gzip file and removes the raw segment. It also removes each compaction result that a later result holds. Each reference `SEGMENT:LINE` returns the same bytes afterwards. The reply and the record of the run hold `archive`: the count of compressed segments, the count and the bytes of removed files, the reasons of the files that stay, and `errors`. The archive also [packs the wave events of each finished day](wave-events.md#pack-the-receipts-of-finished-days). An error stops neither the run nor the other steps of the archive. A run that the user stops archives nothing, and no other command archives.

## Select questions and assess individual characteristics

For a staged investigation, supply the occurrence, function and interface in
the request conditions. A child question matches when its ID and evidence
requirement match the group's `question_id` and `id`, its function matches
`affects` and its interface matches `scope`. For example, pressure sensing
at a sensing port can prioritize a range question. Isolation at a shutoff port
can prioritize leakage. The request keeps every explicit question. Required
evidence still applies to managed operations.

When an operation has more than one duty, its input can include `functional_duties` as a list of `function` and `interface` pairs. Add `occurrence` to distinguish repeated interfaces in both the input and the procedure groups. The selector checks each duty against the procedure groups. For design, failure analysis and reconstruction, supply `intended_state`, `transition` or `retention` in the conditions when applicable. Link the matching `verify-intended_state`, `verify-transition` or `verify-retention` question to its own evidence requirement. An uncovered duty produces a question and a gap. Supply the applicable procedure before drawing a conclusion. A group can connect an observation to a generated question by using `verify-mating_faces`, `verify-exposure` or `verify-assembly_direction` as its `question_id`. The caller reads the group's own evidence requirement. Inspect `scoped_gaps` for any check without a pinned answer.

For a known project alias, supply an explicit `alias_map` on the evidence requirement. The target must belong to the permitted inventory. For example, map `manual` to `plant` only if the catalog lists `plant` for this request. A missing target leaves that requirement without support. Keep the independent checks. Use `related_terms` for additional local search phrases. The caller follows advancing pages for functional investigations and keeps earlier observations if the catalogue interrupts a search. A catalogue offset rejection leaves the search incomplete. A prior provision still needs the applicable edition, scope and revision. A required bibliography entry stays mandatory after an early hit.

Compare equivalent lengths in mm, cm and m, times in ms and s, pressures in Pa, kPa and MPa, and forces in N and kN only when quantity, scope and conditions agree. The comparison keeps the original units. Inspect the source basis for other unit combinations.

After an applicable term search misses, the selected investigation can use
local discovery and check an original passage at the same edition and locator.
Inspect `required_evidence[].attempts` for the query and source state. Follow
a returned continuation only while the source revision matches. A missing
original leaves a gap. A passage recovered for method review cannot establish
a dimension. An exact identity lookup requires no additional investigation.

A procedure can supply `assessments.characteristics` for its investigation.
Each entry uses the occurrence fields in [reporting](reporting.md) and names
`evidence_groups` or `claim_ids`. For a direct assessment use
`harness.decisions.produce_characteristic_delivery(investigation, assessment)`.
The domain assessor supplies observations, verdicts, applicability, checks
and feasible alternatives. Give each option a name, feasibility, reason and
supporting claim IDs. Record an unavailable claim as a gap. Keep nominal size
and fit separate. A sole feasible supported method can be recommended. Use
`owner_reserved` when the owner controls selection, or supply a specific
`selected_alternative` and `selection_policy` for an existing decision.
Preserve each conflict. The caller can send the resulting `delivery` list
to the report comparison. A recommendation grants no authority to edit a part.

Set `question_type` to `cause` when comparing possible causes. Cite the diagnostic method separately from the observation that supports the cause. A diagnosis cannot establish a correction size. A remedy requires evidence for the applicable constraints.

For an interface near protected work, supply the specific `region`, a `scope_source` with locator and revision or SHA-256, and `permitted_operations`. The assessor needs `analyze` to judge that interface and also `advise` to recommend a remedy. Neither permission allows a change. For example, a procedure can allow advice on an exposed terminal while excluding its sealed enclosure.

For a measurement tied to a particular profile, use `reference_requirements` keyed by claim ID. Supply the required `source` with ID, locator and revision or digest and a `reference` with the applicable profile, frame, station or operating state. The original observation must carry matching values. Resolve a mismatch at the source. Keep unrelated results. Use `constraint_checks` on an adjustment to map each constraint claim ID to its required typed value.

### Investigation inputs and later work

Use `scope.knowledge.sources` for permitted catalogue aliases, `term` for discovery and `recall` for task memory. A software investigation can add `scope.software_inventory` with project-relative `files`, an exact `symbol`, optional `command` and prior `revision`. Static call relationships indicate possible paths. Runtime receipts establish execution.

Connect a goal to its original instruction with `owner_instruction_ref`. For later work, supply matching operation and discipline in `conditions.exposure_scope` and identify the tracked component. The review checks `effect_review.correction_runner`, `correction_revision` and `correction_at` against the applied receipt. Missing cost allocation or independence evidence leaves the corresponding comparison unknown.

### Document selection and result context

The prompt hook supplies document candidates for an active document request and a writing context for a subjectless result request with one validated current-task receipt. The hook keeps a question about a template separate from a request to create a document. The `template_results` setting controls the displayed candidate count independently of `discipline_results`. The full interpretation retains the remaining candidates and the selection evidence. When the continuation is unavailable, the hook reports that state.
