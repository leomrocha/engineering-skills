# Engineering Skills multi-client project setup

[Engineering Skills](../../README.md) › [Setup and client controls](../../DOCUMENTATION.md#setup-and-client-controls)

The `components` of [engineering-package.json](../../engineering-package.json) name the skills of a package. The setup adapter copies the selected skill folders with Python, stores a versioned runtime in the project, and adds guidance to the selected client's project instruction file. See [client compatibility](adapter/COMPATIBILITY.md) for the surfaces and evidence.

## Build the runtime

From the repository root, build a packaged runtime in a separate directory. Keep the installation project, runtime build, and setup stage separate. The setup needs Python only. It needs no Node.js and no Skills CLI.

```sh
uv run python scripts/package.py build /path/to/engineering-skills-VERSION.zip
unzip -q /path/to/engineering-skills-VERSION.zip -d /path/to/engineering-skills-runtime
```

The installer takes code from the runtime manifest. Engineering Writing is text-only. Engineering Format and Feature Tolerances use Python standard-library tools. Retrieval reads the designated checkout through the [project catalog](../../kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server). Keep project and private observations in separate files.

For the controlled-language candidate, follow the [controlled-language operator guide](../../docs/controlled-language.md). Use the client-specific skill directory for direct Format. Use the project-root helper for local checks, audit and private retrieval. The setup client ID selects the skill directory and instruction file. No controlled-language hook adapter is included.

## Preview and apply project setup

Run from the repository root. Replace the three paths with the project root, a new external stage directory, and the packaged runtime.

```sh
uv run python installers/multiclient/adapter/project_setup.py stage \
  --client codex-cli --project /path/to/project --stage-dir /path/to/setup-stage \
  --runtime /path/to/engineering-skills-runtime --skill engineering-discussion
```

Omit `--skill` to install all skills of the package. Inspect the printed plan and `plan.json` for the target paths, current file hashes, selected skills, and runtime code digest. After approving the exact plan, use its ID:

```sh
uv run python installers/multiclient/adapter/project_setup.py apply \
  --stage-dir /path/to/setup-stage --approval PLAN_ID
```

Apply copies each selected skill folder from the project runtime into the skill directory of the client. Apply then writes one entry for each skill into `skills-lock.json` (format version 2). Each entry has the keys `source` (the project-relative runtime folder), `sourceType` (`local`) and `tree_sha256` (the checksum of the skill folder). Apply keeps the other entries of `skills-lock.json`.

Add `--adopt-installed` to `stage` when the selected skills already exist in the skill directory of the client, for example from an earlier copy or a Skills CLI install. The plan lists adopted skill directories separately from new writes. Adoption requires skill files that are byte-identical to the runtime skill folders. Approval transfers those copies into project setup management and points their lock entries at the verified project runtime. Apply preserves the adopted files. Disable may remove unchanged adopted copies. A new `stage` and `apply` copies them again from the project runtime.

The reply of `apply` and of `bind_runtime.py` has the key `data`. Its `message` names the knowledge bases that the project can read, the absent files, and the reason when `.engineering-skills/data.json` names no data checkout.

Both replies also have the key `postgresql`. `driver` is the version of `psycopg` in the environment of the package, whose interpreter runs the project runtime. An empty `driver` has a `reason`, and `install` is the command that adds the driver. Only a [team workspace](../../docs/workspace.md) needs it. The option `--postgresql` of `apply` and of `bind_runtime.py` runs this command, so the package needs an environment and `uv.lock`. `--postgresql-seconds` sets the time limit, and 0 sets no limit. After a failed installation the project setup stays, `fault` gives the reason, and the exit code is 2: correct the cause, and run the command `install`.

The binding records one SHA-256 for each code file of the runtime in `code_sha256`. The project helper `.engineering-skills/run.py` compares them before each command. It runs the command and names each changed or absent file on standard error. It also names each file that the package does not hold, because a new Python file can take the place of another module. It reads no `__pycache__` folder. The reply of `scripts/package.py route` repeats this in `runtime_state`, `runtime_changed_files` and `runtime_message`. `runtime_state` is `MODIFIED` when a file differs, and `NOT_RECORDED` when an earlier installer wrote the binding without digests.

Open a fresh client session and start with the engineering task. The installed guidance describes role selection, routing, database lookup, and the project's approval boundaries. Codex CLI's `debug prompt-input` displays prompt context. Live qualification requires observing a fresh client use the project instructions, router, skill, or database where the task calls for them.

**Capture question.** The plan of `stage` holds the key `capture`. Its state is `not asked` with one question for the user: does this project record its events in its own folder `_local/`, on or off? Give the answer with `--capture on` or `--capture off`. `apply` then runs `eng_sk capture on` or `eng_sk capture off` after the last managed write, so a later update asks no second time. Without an answer the setup changes no capture, and an existing `.engineering-skills/capture.json` stays as it is. `existing_setting` in the plan gives its present state. An answer that differs from the existing setting changes `enabled` only, and each file of the capture stays. When this step fails, the finished setup stays, and the reply names the command for a retry. `project_upgrade.py stage` asks the same question. A disable and a rollback keep the capture files. See [Capture workflow evidence](../../docs/harness.md#capture-workflow-evidence).

**Commit hook question.** The plan of `stage` also holds the key `commit_hook`. Its state is `not asked` with one question for the user: does this project install the Git hook for commits, on or off? The hook leaves ignored files and agent changes of the marked text of a person out of a commit, and it asks a person no question. Give the answer with `--commit-hook on` or `--commit-hook off`. `apply` then runs `harness/commit_service.py install-hook` or `remove-hook` for this project after the last managed write. Without an answer the setup changes no hook. The hook starts through `.engineering-skills/run.py`, so an update of the project keeps it. When this step fails, the finished setup stays, and the reply names the command for a retry. A disable keeps the hook: `remove-hook` removes it. See [Review and write an authorized local commit](../../docs/architecture/agent-guide.md#review-and-write-an-authorized-local-commit).

**Project graph scope.** The setup plan offers all eligible tracked sources under explicit owner confirmation. It leaves current policy intact and starts no refresh. Use the named terminal decision and follow the private-scope and refresh steps in the [project graph guide](../../docs/project-graph.md).

## Run a task through Pi

The extension `installers/multiclient/adapter/pi/engineering-skills.ts` connects one Pi session with the project. It needs no install. Start Pi in the project folder:

```sh
pi -e /path/to/engineering-skills/installers/multiclient/adapter/pi/engineering-skills.ts
```

1. The model gets the tools of the action service: `eng_sk_inspect`, `eng_sk_status`, `eng_sk_summary`, `eng_sk_recall`, `eng_sk_workspace` and `eng_sk_procedure_find` read. `eng_sk_execute`, `eng_sk_resume` and `eng_sk_cancel` work on a request that the operator prepared at the terminal. `--tools NAME,NAME` limits the tools of the session. A request prepared for a named Pi session needs `eng_sk --session SESSION_ID prepare ...` in the trusted terminal.
2. The model gets the context of the prompt hook directly after a prompt that needs it. Ordinary conversation gets none. A control such as `/eng_sk_status` gives its reply to the user and sends no model request.
3. Pi finds the skills in `.agents/skills` and the instructions in `AGENTS.md`. The [project setup](#preview-and-apply-project-setup) with `--client pi` writes them. Pi 0.84.4 requires project trust to load these skills. For a project you trust, `--approve` grants access to project files for one run. The separate `--engineering-trust` option controls the Engineering Skills runtime.
4. The extension runs `uv run --no-sync --offline --no-cache --project PACKAGE python`. Set `ENGINEERING_SKILLS_PYTHON` to use another Python program, version 3.12 or later.
5. The [command hook](../../docs/harness.md#command-hook) reads each `bash` command before it runs. Its rules apply when the work is in the package folder that holds the extension. A warning stands at the end of the result, and the second try of a stopped command asks the user.

**Installed runtime.** The Pi extension and the bound project runtime can come from different revisions. Reloading Pi refreshes the extension and skills; it does not upgrade the runtime in `.engineering-skills/binding.json`. If `eng_sk project-hook-evidence UserPromptSubmit` returns `hook evidence requires current inventory scope`, check the bound runtime version. The current reader reports `source: UNKNOWN` for a stale snapshot and still checks registration and invocation. Use the [project upgrade procedure](#update-or-roll-back-an-installed-project) if the binding still selects the older reader.

**Trust.** A project can select its own runtime in `.engineering-skills/binding.json`. The extension asks before it runs this code. In the modes without a question (`-p`, `--mode json`) it starts nothing, names the binding, and Pi goes on without the tools. Add `--engineering-trust` at the end of the command, or `--engineering-trust=true` at another place, to approve this code for one run. The extension of that runtime itself needs no question: the user selected it with `-e`.

An approval covers the code that is present at the start: `binding.json`, `run.py` and each file of the runtime folder. The extension checks the approved runtime before tool registration, each tool call, each prompt and delivery of its context. A startup callback records the session reason. The extension records list receipt and tool registration separately. At shutdown it closes the action service even if it cannot append a receipt. It retries the same pending metadata receipt on a later callback and the session reader counts its identity once. The closing callback does not need another prompt. A missing host receipt leaves that observation unknown. After a change it does not run the code, and it names the binding. A new session asks again, and `--engineering-trust` covers the first session of the process only. A binding that appears after the start leaves the existing package available for reads and stops effects. Start a newly approved session to write or dispatch. The extension names the new binding once. The runtime must stand below the project folder.

**Limits.** A file of an approved runtime that changes between the comparison and its load can still run. The comparison reads no folder behind a symbolic link. Pi 0.75.5 runs the code in `.pi/extensions` of a project without a question, before this extension can act. Start Pi for an unknown project with `--no-extensions --no-skills -e PATH`. The extension isolates no process: `bash`, `edit` and `write` of Pi keep the access of the user, also to the journal and to the terminal commands of the operator. Only the host, a container or another user account can isolate them. The launcher enforces its rules for its own tools: a procedure that Pi starts through them runs in the [procedure sandbox](../../docs/harness.md#protections-of-a-run). The commands `steer` and `follow_up` of the RPC mode give a prompt without the context of the hook. The command `prompt` with `streamingBehavior` gives it. The model selection belongs to Pi, and the policy of the launcher governs `eng_sk dispatch` only.

**Recovery.** A stopped call and an ended service leave the effect unknown. Nothing repeats the call, and a started run goes on to the journal. Read the request with `eng_sk status REQUEST_ID`. After a killed run the operator runs `eng_sk recover REQUEST_ID` at the terminal, and the model can then use `eng_sk_resume`.

**View.** Show the instructions, the calls, the results and the cost of a stored session. Run it in the project folder:

```sh
uv run --offline --no-sync --project /path/to/engineering-skills python -B \
  /path/to/engineering-skills/installers/multiclient/adapter/pi_view.py SESSION_FILE
```

The [launcher guide](../../docs/harness.md#run-a-task-through-pi) defines the states of the view. `runs[].settled` and `runs[].settled_aborted` show Pi's final agent-settlement receipt. The adapter also records one `tool_completed` receipt for each finalized Pi tool call; it records identifiers, tool name, error state and duration, but no tool output. Pi writes a session file after the first answer of the model.

`uv run --offline --no-sync python -B benchmarks/pi_execution.py` in the source checkout shows these cases with invented procedures, a disposable home and a synthetic model on 127.0.0.1. It needs `pi` and `node` on the `PATH`.

### Reuse Pi user extensions

The Pi package `@earendil-works/pi-coding-agent` version `1.12.0` declares the `MIT` license in its package metadata. Its bundled `subagent`, `plan-mode`, `handoff` and `notify` examples belong in Pi's user extension configuration; Engineering Skills neither copies nor replaces them. The Pi `subagent` example owns child-process execution, chain transport, cancellation and child usage display. Pi `plan-mode` owns host-side read-only tool restriction. Engineering Skills supplies the request, procedure, authorization, evidence and verification rules to a child assignment.

The bundled subagent example records child usage in its own tool result but does not add it to the parent Pi session totals. Load [subagent-usage.ts](adapter/pi/subagent-usage.ts) with that example to append every child assistant response through Pi `appendUsage`; Pi and `pi_view.py` then count the child usage in the parent session. A child launched by that example has its own Pi process and session behavior. Engineering Skills must not claim a checked delegation, runtime trust or action-service access without separate observed integration evidence.

## Correct a damaged binding

A binding is damaged when `binding.json` is absent beside `run.py`, holds no JSON object, or lacks `package_version`, `runtime_path`, `code_binding_version`, `runtime_helper_sha256` or `scope`. A wrong type of one of these fields or of `code_sha256` is damage too. Then no program selects the project runtime.

1. `installers/native/launch.py`, the start of the client plugins, runs its own package. The knowledge server reads the knowledge bases that `.engineering-skills/data.json` names. Each reply holds a warning with the file, the damage and the command that writes the file again.
2. `.engineering-skills/run.py` stops with exit code 3 and the same command, because it has no other package.
3. A hook call gives the text in `systemMessage` and blocks nothing. A call with `--binding SHA256` and a `run.py` whose digest differs from the binding stop.

The command moves the present `binding.json` and `run.py` into the folder `.engineering-skills/replaced-TIME`, and `bind_runtime.py` writes both again from an installed runtime. When several runtimes stand in the project and the file does not name one, the command holds the word `VERSION`, and the user names the runtime. Start the server again after the repair.

## Recover an interrupted setup

`apply` writes `.engineering-skills/setup-journal.json` before its first change and deletes it after its last one. When the process stops between them, a second `apply` with the same plan restores the earlier files and applies the plan again. The command `recover` restores the earlier files only:

```sh
uv run python installers/multiclient/adapter/project_setup.py recover --project /path/to/project
```

The commands `stage`, `stage-disable`, `apply-disable` and those of the upgrade adapter stop while the journal exists. Their message names the plan ID and the `recover` command. `recover` keeps text that a user added to the instruction file after the stop. It deletes a copied file of a skill folder or of the runtime only when the file holds the copied bytes. The key `kept` lists each other file with later edits, and each file in these folders that the setup did not write. A second `apply` keeps and names the same files. It then stops before its first write, because the folder exists.

## Install the project-owned Codex SessionStart hook

The project-owned hook is the preferred route for the current Engineering Skills installation. Full project setup must already provide `.engineering-skills/run.py`. From the Engineering Skills checkout, stage the hook for the project and inspect the preview and plan before applying:

```sh
uv run --locked python -B installers/native/activate_local.py \
  --stage /path/to/session-hook-stage preview --session-hook-project /path/to/project
uv run --locked python -B installers/native/activate_local.py \
  --stage /path/to/session-hook-stage apply --approval APPROVAL_VALUE
```

Copy `APPROVAL_VALUE` from the `approval` field in the `preview` output. Use the same stage directory and approval value with `rollback` to restore the previous project hook. After a runtime upgrade, preview and apply activation again so the hook records the updated router digest. Roll back activation before rolling back the runtime. From the project root, run `python -B .engineering-skills/run.py scripts/eng_sk.py control '/eng_sk_hook session status'` to inspect configured owner, effective permission, registration, trust, expected digest and recovery. Confirm changes in the trusted project terminal. In Codex, open `/hooks`, inspect and trust the exact hook definition, and review it again if its hash changes. Start a fresh CLI session after registration or trust changes. Restart Codex desktop after changing local plugin files. Record host delivery only when a model request contains the router text and expected digest. The current trusted host delivery result is `UNKNOWN`.

## Update or roll back an installed project

The project upgrade adapter updates code-only bindings with or without registered clients. A standalone binding with `clients: []`, `selected_skills: []` and no client registry updates its runtime, binding and launcher without creating client instructions or a registry. Registered clients keep their managed instruction and skill updates. The new package version must equal or exceed the installed version. For a binding from a data-bearing installer, use the legacy transition below. The project owner retains `.engineering-skills/data.json` and additional KB catalogs through code upgrades and rollback.

```sh
uv run python installers/multiclient/adapter/project_upgrade.py stage \
  --project /path/to/project --runtime /path/to/new-runtime \
  --stage-dir /path/to/update-stage
uv run python installers/multiclient/adapter/project_upgrade.py apply \
  --stage-dir /path/to/update-stage --approval PLAN_ID
```

An upgrade replaces the managed block of the instruction file and keeps the text before and after it. When the block itself differs from the installed bytes, the upgrade stops and names the file.

Review `plan.json` before applying. It lists the before and after fingerprints for the managed paths and the old and new code versions. The preview runs the setup against a disposable set of managed project files. The apply operation stops if a reviewed file changed. Keep the stage directory for recovery and rollback.

When the runtime path changes, the preview lists the prior cache in `runtime_cache.previous` and independently verified stale caches in `runtime_cache.stale`. Apply verifies the replacement files, binding and lock before retiring the prior cache. The approved stage includes a rollback copy of that prior runtime. Stale caches are eligible when their version does not exceed the replacement version, their files match the code-only manifest and content-addressed directory name, and no active binding or local skill lock points to them. Apply lists retired caches and any reviewed caches left in place, with reasons. Stale caches have no rollback copy. The option `stage --keep-runtimes` retires no cache, so a program that uses an earlier runtime continues. Caches with an owner addition, database, link, unrecognized contents or a change after review stay in the project. The legacy transition retains its data-bearing runtime. This operation only handles the selected project's runtime cache. Disable, user-wide installations and plugin caches have separate lifecycles.

Run `rollback` with the same stage and approval arguments to restore a completed update. Run `recover` with those arguments to restore an interrupted update before retrying. These commands preserve edits that conflict with the reviewed state and report the path. A legacy Codex installation recorded no original instruction-file bytes. Migration preserves the owner text prefix as stored by that installer, including its newline normalization.

## Transition a legacy project binding

Use the matching upgrade adapter and code release. Supply the existing data checkout explicitly. The preview reports each canonical file as present or missing. The MCP reader checks schemas when the owner starts it. The preview reports the old DB path and checks its filesystem metadata. Even an unchanged installation checksum leaves the contents and ownership of the old records unknown.

```sh
uv run python installers/multiclient/adapter/project_upgrade.py stage-transition \
  --project /path/to/project --runtime /path/to/code-release \
  --data-root /absolute/path/to/data-checkout --stage-dir /path/to/transition-stage
```

Review `plan.json`. If the old file may hold project records, keep its path for separate owner reconciliation. To select the designated checkout now and retain the previous files, give both the plan ID and the explicit retention option.

```sh
uv run python installers/multiclient/adapter/project_upgrade.py apply \
  --stage-dir /path/to/transition-stage --approval PLAN_ID --retain-legacy-data
```

Read `transition.canonical_files` in the preview. Each alias shows `present`, `subset` or `missing`. The preview lists unavailable lookups in `transition.database_errors`. Missing databases allow the code upgrade to continue, even when no canonical database exists. Restore the missing files to recover those lookups. If availability changes between preview and application, repeat the preview to review the new selection.

The transition keeps the old runtime and DB at their existing paths. It preserves the project catalog setting. A conflicting owner data root, modified managed skill, unsafe path or unfamiliar legacy layout requires separate review. A disabled project retains its disabled state. The transition manages local code, binding and instructions. It leaves client MCP registration with the owner.

Keep the stage for `rollback` or `recover`. Rollback restores the previous binding, launcher and owner configuration. The previous launcher again uses its prior data selection. If the retained runtime or a managed path changes after preview, the adapter stops before applying or rolling back that plan. Separate reconciliation requires a decision about the old records and their permitted destination.

## Disable one project

```sh
uv run python installers/multiclient/adapter/project_setup.py stage-disable \
  --project /path/to/project --client codex-cli --stage-dir /path/to/disable-stage
uv run python installers/multiclient/adapter/project_setup.py apply-disable \
  --stage-dir /path/to/disable-stage --approval PLAN_ID
```

Inspect the disable plan before applying. The adapter removes unchanged managed skill folders with Python, removes the managed block from the instruction file, keeps the text before and after it, retains the runtime and the lockfile, and preserves owner-edited skill copies. When the block is edited, repeated or absent, the adapter leaves the instruction file as it is, removes the other managed files and gives the reason in `instruction_kept`. A client with a shared project skill directory must be reviewed with the other client. Session-only behavior depends on the client. The setup adapter operates at project scope.

Disable or roll back the SessionStart hook separately through the project hook controls or the `activate_local.py rollback` command before removing project setup. The hook status reports its owner, trust and recovery path.

## Run the installer fixtures

The fixtures stage manifest-listed code in temporary projects. Set `ENGINEERING_SKILLS_TEST_RUNTIME` to select a different code source. Upgrade tests use the Python project installer and a distinct code baseline. Run from the repository root.

```sh
uv run python -B -m unittest discover -s installers/multiclient/tests -v
```

The fixtures exercise disposable projects. After integration, open a fresh opted-in project session with the selected client. Check a writing request with no data root, then enable the catalog and retrieve a cited record through each authorized alias. The file-layout checks cover the client targets in `adapter/clients.json`. A fresh session provides separate evidence for client discovery and tool use. They cover installation paths, reinstall after disable, project isolation, collisions, CRLF instruction preservation, update, rollback, and recovery. [Candidate design and manifest metadata](CANDIDATE.json) records the source version and pins.

Each build writes a SHA-256 receipt beside the archive. From the archive directory run `sha256sum -c engineering-skills-VERSION.zip.sha256` before extracting. [CANDIDATE.json](CANDIDATE.json) names the archive and the receipt of the reviewed candidate. Earlier hashes are labeled in `CANDIDATE.json`.
