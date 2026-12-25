# Engineering package format 1

[Engineering Skills](../README.md) › [Architecture and implementation](../DOCUMENTATION.md#architecture-and-implementation)

The package root contains engineering-package.json. Use Python 3.9 or later for the reference resolver. Resolve reads metadata and returns JSON. The operation's caller controls execution.

1. **Distribution.** The manifest names the package, release version, integer format version, component list and exact file list. Build includes only the listed files. Create a zip using `uv run python scripts/package.py build dist/engineering-skills-VERSION.zip`. Build writes the digest receipt `engineering-skills-VERSION.zip.sha256` beside the archive; `sha256sum -c` reads it. The reply names both files and lists in `broken_links` each relative link of a Markdown file whose target the package does not hold. The archive holds the example settings `.env.example`. Build refuses `.env` and `.env.local`. Without `.env`, each command uses the default values that `.env.example` shows. Extract it into an empty directory to use a separate installation. The package root is the parent of the scripts directory.
2. **Components.** Every component has a unique ID, readable name, kind, owner and relative path. A profile names its level-two Markdown heading. A skill refers to its instructions. An operation refers to a bundled contract and the exact contract version required. A consumer's on_request list names operations to resolve only when requested.
3. **Ownership.** Engineering skills owns role definitions and professional procedures, including the feature tolerance procedure. Store feature limits, evidence and assessments in the owning project. The CAD Models repository owns asset records and the search implementation. The 3dmodeling repository owns CAD operations. Simulation and knowledge providers are planned. The package carries the operation contract used by its caller. A changed required input, unit or result meaning requires an incompatible contract version.
4. **Local bindings.** The package root contains the default configuration file `contracts/config.json`. Git tracks this file. It has the keys `projects` and `collections` with no entries. Without `--config`, `scripts/package.py` reads `contracts/config.json`. Copy `config.example.json` to a machine-local file and set its paths. Use `--config PATH` before the subcommand to select the machine-local file. Provider, project and collection paths are relative to the configuration file or absolute on the local machine. Provider bindings declare the supported operation version. For catalogue lookup, the provider script digest also pins the qualified implementation. Requalify the lookup when that script changes. A provider binding can hold the key `verified_entry_sha256`: a map from an operation ID to the SHA-256 digest of a provider entry that the machine owner verified. The resolver accepts the entry when its digest equals the contract fingerprint or the digest of this map.
5. **Resolution.** Run `uv run python scripts/package.py resolve mechanical-engineer` to read the named section together with the bundled profile_procedure. Run `uv run python scripts/package.py --config settings.json resolve catalogue-lookup` for the provider root, entry point, inputs, outputs and checks. Resolve a named project or collection with `location projects ID` or `location collections ID`. Errors name the affected entry and exit with status 2. Only the explicit build command writes a distribution.

The Engineering operation launcher supports optional scoped method retrieval in version 0.5.25. The package exports the existing `hook`, `prepare`, `execute` and procedure inspection entry points with the fields documented in [Engineering operation launcher](../docs/harness.md). The catalogue exports bounded continuation using `page.next_offset` and `page.snapshot`. Legacy clients can still request literal substring search.

The commands `scripts/eng_sk_procedure.py catalogue` and `show` give the stored procedures and the registered capabilities with goal, typed inputs and units, outputs, effects, interface revision, availability and the absent fields. `find`, `searches` and `choose` search them by goal, judge the conditions of a request, and keep the search and the selection in the private journal. See [Reuse and compile engineering procedures](../docs/procedure.md).

Version 0.5.26 exports the [engineering planning contract](engineering-plan.json) through `eng_sk plan` and the exact `/eng_sk_plan` prompt command. Both accept the same project case. The planning report uses the same canonical decision, options, source pins, stages and recommendation. The planning command proposes work and carries no execution authority.

Version 0.5.27 adds operator-only `eng_sk decide`, `eng_sk stage-check` and `eng_sk stage-result`. The Engineering Actions MCP server accepts previously prepared job IDs. It cannot record decisions, authorize effects or supply a replacement stage reference.

A project governs operations with the `stage_control` policy object. Set `project` to the case project identifier, `operator_uid` to the designated operating-system UID, `journal` to that operator's absolute project journal directory, and `governed_operations` to an operation-to-runner map. Use `local`, `cad` or `model` for the runner. A registered helper with `require_stage: true` requires a governed `local` stage. Model operations use the dispatch task name. Use `versions_path` for the project-relative JSON map of current input revisions when routes pin inputs. Under `reviewer_records`, map each role to the authorized reviewer `actor` and relative JSON `path`. Each reviewer file holds one record or an array of records. A record supplies its `id`, `actor`, `role`, `disposition`, `scope`, and the project, route, stage and artifact revision identifiers.

Each decision event supplies `event_id`, `disposition`, `project`, `route_id`, `route_revision`, `artifact_revision` and `scope`. A `choose` event supplies the project-relative `case`, `plan_digest` and `route_digest`. Later events supply `stage_id`. An `approve`, `object` or role `withdraw` event supplies `role` and `review_record_id`. A withdrawal of execution authority supplies `authorization_event_id`. A `ready` event records completion of a stage with no executable operation. An `authorize` event supplies `request_id`, `operation` and `input_digest`. A CAD authorization supplies `effects`, each with `effect_id`, `target`, `payload_digest` and optional `parent_effect_id`. Declare parents before children.

A governed job carries a `stage_ref` with `project`, `route_id`, `route_revision`, `stage_id`, `artifact_revision` and `authorization_event_id`. Prepare CAD and model jobs before using their runner. The `stage-check` request supplies the same `stage_ref`, `request_id`, `operation`, `effect_id`, `target` and `payload_digest`. A child supplies `parent_handoff_id`. An editor target supplies `document_id` and `revision`. A batch target supplies `source_digest` and `output_target`. A successful check returns one `handoff_id`. Submit the result under the original ID using `stage-result` with `request_id`, `handoff_id`, `result_digest`, `software_status` and optional `engineering_verdict`. Version 0.5.28 CAD clients also supply the original `target`, `payload_digest` and `effect_id` together. The journal compares all three with the recorded handoff. The client uses a receipt for publication only when the reply gives `status: RECORDED`, the same `handoff_id`, `current: true` and `binding_verified: true`. A receipt from a client that omits the three binding fields returns `binding_verified: false`. On replay the journal checks current stage eligibility and preserves the historical receipt. A stale historical receipt returns `status: QUARANTINED`, `current: false`, and the `recorded_status`. A recorded handoff prevents another effect with the same ID. Reconcile interrupted effects by their original identifiers. While the outcome of an effect is unknown, `stage-check` of another request with an equal `payload_digest` on the same `document_id` or `output_target`, also with another `revision` or `source_digest`, returns `status: BLOCKED` with `open_effects`. A second, different receipt replaces a receipt with the outcome `UNKNOWN`. It needs all three binding fields, and `observed_effect` when the effect declares `expected_effect`.

A case review can pin indirect decisions under each prior decision's `dependencies` map from decision ID to revision. The tool reopens a dependent decision when a dependency reopens, changes revision or disappears. The tool keeps independent decisions with current pins.

Version 0.5.29 exports `eng_sk stage-cad OPERATION --manifest PATH` for the installed CAD reader package. The launcher checks its reader descriptor and bundles only the declared dependencies. It runs the regression cases for the isolated projection and purpose readers before offering a revision for review. The other descriptors identify a project runner. The reader consumes an `operation` and `inputs` envelope and returns the same operation, the result and the exact request digest.

Version 0.5.41 adds scoped question and source checks, per-interface advice permissions, shared goal choice checks and reader-specific findings with source references. The [report comparison caller](../docs/reporting.md#run-one-investigation-and-compare-both-reports) distinguishes engineering coverage from publication. Read the [launcher guidance](../docs/harness.md) for retrieval and recovery. Local packages preserve the current capture settings.

Version 0.5.40 adds local request suggestions, evidence comparisons and outcome review. A project can supply its own software engineering knowledge base through its catalog. The package includes the offline case consultation and curation programs. The source checkout retains the corpus registers, competency questions, improvement targets and benchmarks. The local request classifier uses the standard Python library and requires no model download.

Action MCP execute and resume accept `request_id` and optional `response_mode` of `full` or `compact`. `eng_sk_summary` reads a compact result by request ID. `eng_sk_status` reads the whole record. The compact result separates the software status, engineering verdict, approval rule and authorization reference.

The package holds each file that a relative link of its Markdown files names. Runtime component and operation lookup uses the manifest and the selected local bindings.

### Run the tests

`uv run python -B scripts/run_tests.py` runs each test module of `tests/` and `installers/*/tests/` in its own process. Each module gets its own folders for state, settings and cache. Its cache folder links to the models and the indexes of the user cache, and holds its own folder of the shared model process. A path selects a module or a folder. The report names each failure, and each skip with its reason. The exit code is 0 when no test failed and each skip belongs to another platform. `--fail-on-skip` counts each skip. `--timeout SECONDS` stops a module after that time, names it and keeps the results of the other modules. No time limit applies without this option.

The engineering knowledge tests read `kb/engineering/engineering.sqlite3` of the checkout without a change. `KB_TEST_DB=FILE` selects another file, and an empty `KB_TEST_DB` selects none. A package holds no database: without `KB_TEST_DB` these tests skip, and the report says so.

### Review a selection or handoff

Run `uv run python -B scripts/package.py review-case CASE.json`. This reads a PROJECT record and prints the original evidence and assessment for local retention. The owner supplies applicability conditions and required detail. The command compares recorded observations; it does not authorize actions. Keep installation mappings LOCAL. Submit COMMON candidates to the existing independent review and two-case gate.

A case has case, stage, owner, decision, inputs, resources and prior_decisions. In inputs store named observations or revision identifiers. Each resource records id, when (all named values must match), severe (boolean), needed_detail, observed (unused, early, on_time or late), and observed_detail when used. Include the decision rationale, outcome and cost/benefit with units when known. Use unknown for unobserved outcomes and omit unavailable inputs or use null. For each prior decision include id and input_versions mapping all dependencies to their pinned values. Preserve completed checks and deferred questions in the record. Store receipts as successive project revisions. See tests/test_selection.py for a runnable synthetic example.

When both avoided_rework_minutes and cost_minutes are supplied, the receipt gives their difference as net_minutes. Keep measured and estimated values labelled in the project. Without comparable observations the net value stays null.

### Engineering review and extraction in version 0.5.30

The `software-engineer` profile uses `software-engineering` when the project permits software work. Active routes include the specialist digest. Engineering Discussion includes `references/change-impact.md`. The command `kb/resources.py impact` and MCP tool `impact` list dependents within the reported scope. Clients continue with both the next offset and the snapshot. See the [query contract](../docs/kb-search-interface.md).

The command `kb/extract.py inventory` reports scan coverage. Extraction continues after a malformed input, logs individual results in `extract-log.jsonl` and stops publication on output failure. See the [retry procedure](../kb/EXTRACT.md).

### Engineering command catalogue and discovery

Version 0.5.30 distributes `contracts/engineering-commands.json` as the command catalogue. The package manifest's `command_skills` list names 15 generated explicit-only skill directories. Each directory contains `SKILL.md` and `agents/openai.yaml`. The distribution build verifies that the generated files match the catalogue. The procedure component list continues to supply automatic role routing.

The Codex project setup selects the command entries with the normal full setup or with `--command-skills`. Use the same option on a reviewed upgrade to add the project layout to a prior binding. The upgrade also supports `--no-command-skills` for removing its owned project command entries. The Codex marketplace bundles the command entries only with its separate `--command-skills` option. Keep one discovery layout and one prompt hook owner.

The launcher recognizes exact command lines. The prompt hook previews writes. The trusted project terminal applies operator changes, and `eng_sk menu` requires a fresh confirmation. The package continues to expose `eng_sk_status(request_id)` for the MCP job status and uses `/eng_sk_status` for the system summary. Both MCP services retain separate project permission switches.

The [ChatGPT controls builder](../docs/chatgpt-controls.md) emits a skills-only portable ZIP, individual skill folders and a Markdown command card. The operator carries commands and redacted receipts between the client and the local terminal.

Codex SessionStart uses a separate owner and preference from UserPromptSubmit.
The native builder selects the Codex startup layout with `--session-hook`.
`--no-session-hook` selects the hook-free startup layout. The Codex project
alternative uses reviewed native activation with `--session-hook-project PATH`
and a matching project runtime binding. Select one SessionStart owner for each
project. The plugin and project layouts keep prompt routing independent.

The producer reads the router and project helper as data. The startup command
pins the version, router SHA-256 and helper SHA-256 from the build. The project
owner receipt identifies the reviewed adapter. A version or digest change
requires a reviewed update and any Codex trust review the host requests.
A disabled harness, session hook or router permission suppresses startup text.
A fresh session discards router text that Codex retained in an existing session.
