# Engineering skills

Check a measurement against a drawing, find the source of a requirement, or resume a design review from its recorded decisions. Engineering Skills gives the assistant procedures for each task. The project keeps the observations, sources and results.

## TLDR Install

Run the installer from the project directory and select the client and skills.

```sh
npx skills add leomrocha/engineering-skills
```

Then tell the agent to use those skills.

For the local knowledge base and task recall, follow [Set up a client project](README.md#set-up-a-client-project). That setup adds the project launcher and connects it to a versioned runtime.

## Documentation

| Task | Guide |
|---|---|
| Start an inspection | [Bore diameter example](#first-task-check-a-bore-diameter) · [Roles and skills](DOCUMENTATION.md#tasks-roles-and-reports) |
| Configure a project or client | [Setup and controls](DOCUMENTATION.md#setup-and-client-controls) |
| Recover earlier work or find a source | [Memory and knowledge](DOCUMENTATION.md#memory-and-knowledge) · [Engineering resource catalogue](reference/engineering-resources.md) |
| Understand the components | [Architecture diagrams](docs/architecture/detailed.md) · [Implementation guides](DOCUMENTATION.md#architecture-and-implementation) |
| Check a source or proposed change | [Bibliography](BIBLIOGRAPHY.md) · [Validation](MANUAL-VALIDATION.md) · [Roadmap](ROADMAP.md) |

[Complete documentation index](DOCUMENTATION.md)

## First task: check a bore diameter

> Use Feature Tolerances. Drawing A specifies a bore diameter from 19.95 mm to 20.05 mm, inclusive. The inspection record gives 20.03 mm. Compare the measurement with the drawing limits and identify the limits used in the comparison.

In this example, the comparison returns `WITHIN`. It applies to the measured diameter. To record the result, ask the assistant to append the drawing revision, limits, measurement and outcome to the initialized private project logbook. Keep the entry reference to reopen the original record.

## Architecture

[![Client hooks supply procedures to the agent. Local checks draw on project records and knowledge sources and produce a report.](images/engineering-skills-overview.png)](docs/architecture/detailed.md)

Engineering Skills supplies the profiles, skills and hooks. The client runs enabled hooks. The project launcher records operations and recalls task state. The knowledge reader retrieves source evidence from enabled collections. [Detailed architecture and data flows](docs/architecture/detailed.md)

Choose a **profile** for the discipline and a **skill** for the task. For example, a mechanical engineer can use Feature Tolerances to check a bore, then Engineering Format to write the inspection record. [Architecture and project setup](docs/architecture/overview.md)

## Memory, recall and knowledge search

[![Task recall follows project records. Knowledge search retrieves procedures and sources from enabled collections.](docs/architecture/recall-and-knowledge.svg)](docs/memory-and-knowledge.md)

**Read a saved observation.** Use the logbook entry reference to reopen the measurement and its drawing revision.

**Resume a task.** Use its request ID to see earlier decisions, competing observations and references that need review after an input changes.

**Find a procedure.** Ask Knowledge Search for a checklist from an enabled collection. Use the source edition and locator to identify the procedure behind the result.

[Save and recall project evidence](docs/memory-and-knowledge.md) · [Sources and design references](docs/design-sources.md)

## Engineering language

The writing and review skills use Simplified Technical English. They check the meaning of technical terms, name the actor and keep quantities, units and operating conditions with each claim. The project records ASD-STE100 Issue 9 as a standard for edition-specific review. [Controlled-language procedures and examples](docs/controlled-language.md)

The package also contains grammar models for French and German instructions. French examples cover infinitive commands and subject–verb agreement. German examples cover formal address and separable verbs. The language collection includes French, German, Italian and Portuguese writing references. The search research also covers Multilingual E5 text embeddings. [Language sources and models](BIBLIOGRAPHY.md#controlled-language-and-multilingual-models)

## Installation and use

Start with a task prompt such as “Use Engineering Skills to review the architectural decisions and available evidence for this building.” Select a profile and procedure that match the task. Choose one installation route for the client. Build a native marketplace only for the selected client.

### General installation with Node.js and npx

From the project directory, use Node.js and `npx` to install individual Agent Skills folders:

```sh
npx skills add leomrocha/engineering-skills
```

Select the skills and client in the installer. This route installs skill folders. It does not create the project runtime or configure a native plugin. For project startup guidance and a runtime binding, use the project setup below. Add `--adopt-installed` to project setup when the selected skill folders already exist from the Skills CLI.

### Prepare the Engineering Skills checkout

Clone the repository and enter its root directory:

```sh
git clone https://github.com/leomrocha/engineering-skills.git
cd engineering-skills
```

Use Python `>=3.12` and `uv`. Synchronize the repository environment from the lock file:

```sh
uv sync --locked
```

Run repository commands from this checkout with `uv run --locked`.

### Set up a client project

Run these commands from the Engineering Skills checkout. Build the runtime archive, extract it to a separate directory and stage one skill for the project:

```sh
uv run --locked python -B scripts/package.py build /path/to/engineering-skills-runtime.zip
unzip -q /path/to/engineering-skills-runtime.zip -d /path/to/engineering-skills-runtime
uv run --locked python -B installers/multiclient/adapter/project_setup.py stage \
  --client codex-cli --project /path/to/project --stage-dir /path/to/setup-stage \
  --runtime /path/to/engineering-skills-runtime --skill engineering-discussion
```

Omit `--skill` to select all packaged skills. Add `--adopt-installed` to adopt byte-identical skill folders already in the project. Inspect the printed plan and `plan.json`, then apply its exact plan ID:

```sh
uv run --locked python -B installers/multiclient/adapter/project_setup.py apply \
  --stage-dir /path/to/setup-stage --approval PLAN_ID
```

The installer adds client startup guidance, installs the selected skills and binds `.engineering-skills/run.py` to the shared runtime. In the configured project, invoke the helper directly with Python. For example, inspect the active local policy from the project root:

```sh
python -B .engineering-skills/run.py scripts/eng_sk.py inspect
```

Select the project knowledge data root separately when the project needs database retrieval. See [project catalog configuration](kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server).

### Register a native Codex or Claude Code plugin

Run one marketplace build command from the Engineering Skills checkout. Set `HOST` to `codex` or `claude` for the selected client. Give the build a new marketplace directory outside the checkout:

```sh
uv run --locked python -B installers/native/build.py HOST /path/to/new-marketplace
```

The output path is the marketplace root. Codex stores the marketplace manifest under `.agents/plugins/marketplace.json`. Claude Code stores it under `.claude-plugin/marketplace.json`. The plugin source `./plugins/engineering-skills` resolves from the marketplace root.

For Codex, register the marketplace root and install the plugin:

```sh
codex plugin marketplace add /path/to/codex-marketplace
codex plugin add engineering-skills@engineering-local
```

For Claude Code, first change to the user's project directory. Register the marketplace root and install the plugin at project scope:

```sh
cd /path/to/project
claude plugin marketplace add /path/to/claude-marketplace
claude plugin install engineering-skills@engineering-local --scope project
```

Use each host's plugin controls to review and trust the plugin, select the installation scope, enable it and reload the client. The build creates plugin files and MCP registration. It does not install the plugin into a client. Keep the Engineering Skills checkout accessible because the MCP launcher runs its source files through the existing `uv` environment.

The Claude Code build includes a `SessionStart` hook. Claude Code runs `hooks/session_start.py` at session start, and that script adds the router text to session context. Codex builds omit `SessionStart` by default. Use `--session-hook` for a plugin-owned SessionStart hook or `--no-session-hook` with the project-owned handler. Select one owner per event. The builder can add an optional prompt hook to either host with `--prompt-hook`. The hook needs the Engineering Skills checkout and its `uv` environment to remain accessible. The local terminal control route needs the project helper that full project setup installs. From the project root, run `python -B .engineering-skills/run.py scripts/eng_sk.py menu` in a trusted terminal to preview and confirm local control actions.

The Codex builder can also add command skills with `--command-skills`. Use that option only when the project does not already install the same command entries under `.agents/skills/`. The project installer can add those entries separately. Do not enable both layouts for the same project because they expose duplicate commands. Both native builds can add the optional action server with `--actions`.

### Start a task and check client routing

Open a new client session after project setup or native plugin installation. Try a task prompt such as:

- “Use the architect profile to review this building layout. Identify the architectural inputs, requirements and evidence that affect the layout, then state the unresolved decisions.”
- “Use the software engineer profile to review this Python module for correctness. Trace each finding to a file and line, then identify the relevant regression check.”

For Codex CLI, the multi-client setup guide describes `codex debug prompt-input`. A generated marketplace and a direct MCP stream check packaging and the shared entry point. They do not establish that a client loaded the plugin or used its tools. See the [multi-client project setup guide](installers/multiclient/README.md).

### Codex SessionStart router context

The project-owned hook is the preferred route for the current Engineering Skills installation. The local verification used Codex CLI `0.179.0`. Untrusted project and plugin handlers injected zero router bodies. The verification records `UNKNOWN` for trusted host delivery and desktop delivery.

After full project setup, preview and apply the project hook from the Engineering Skills checkout:

```sh
uv run --locked python -B installers/native/activate_local.py \
  --stage /path/to/session-hook-stage preview --session-hook-project /path/to/project
uv run --locked python -B installers/native/activate_local.py \
  --stage /path/to/session-hook-stage apply --approval APPROVAL_VALUE
```

Restore the prior project hook with the same stage and approval:

```sh
uv run --locked python -B installers/native/activate_local.py \
  --stage /path/to/session-hook-stage rollback --approval APPROVAL_VALUE
```

Copy `APPROVAL_VALUE` from the `approval` field in the `preview` output. This activation adapter calls it `approval`; project setup and upgrade plans use a `plan_id` field.

Check the selected owner, effective permission, registration, trust state, expected router digest and recovery instruction from the project root:

```sh
python -B .engineering-skills/run.py scripts/eng_sk.py control '/eng_sk_hook session status'
```

Codex requires review and trust for a new or changed hook definition. Open `/hooks`, inspect the exact project hook and trust that definition. A changed definition hash requires review again. Start a fresh CLI session after trust or registration changes. Restart Codex desktop after changing local plugin files. Record host delivery only when the first model request contains the router text and expected digest. Direct adapter output does not establish host delivery.

The local SessionStart hook reads the router and returns context without making a model request. The router text consumes model context tokens. When Codex does not deliver the verified router context, select Engineering Router manually or include it with the first task prompt.

### Use the 15 local command families

Use `python -B .engineering-skills/run.py scripts/eng_sk.py menu` from the project root to view examples, preview local changes and confirm an operation in the trusted terminal. This terminal route needs the project helper from full project setup. Use `python -B .engineering-skills/run.py scripts/eng_sk.py control '/eng_sk_help FAMILY'` to read one family. These command families are also available as portable ChatGPT command entries when the workspace has installed them.

| Command family | Terminal form | Function |
|---|---|---|
| `harness` | `/eng_sk_harness status` | Show or change harness state. |
| `llm` | `/eng_sk_llm status` | Show or change model permission and request location. |
| `vpn` | `/eng_sk_vpn status` | Show or change the VPN confirmation requirement. |
| `providers` | `/eng_sk_providers` | List or change model providers. |
| `services` | `/eng_sk_services` | List or change model services. |
| `models` | `/eng_sk_models` | List or change model deployments. |
| `refresh` | `/eng_sk_refresh` | Refresh saved route availability. |
| `routing` | `/eng_sk_routing` | Show model route eligibility and exclusions. |
| `usage` | `/eng_sk_usage` | Show recorded model usage. |
| `plan` | `/eng_sk_plan CASE.json` | Compare local engineering procedure routes. |
| `help` | `/eng_sk_help` | Show command families and terminal examples. |
| `status` | `/eng_sk_status` | Show project control settings and observations. |
| `skills` | `/eng_sk_skills list` | List, inspect or change skill preferences. |
| `mcp` | `/eng_sk_mcp list` | List, inspect or change MCP server permissions. |
| `hook` | `/eng_sk_hook status` | Inspect hook settings or preview hook attachment. |

When a client cannot invoke a command entry, run `python -B .engineering-skills/run.py scripts/eng_sk.py menu` from the project root in the trusted terminal, enter the requested slash line, inspect the displayed target and scope, and type the confirmation shown by the terminal. The local handler makes zero model requests. A client may spend a chat turn on an attachment, free-text planning or an unhandled prompt.

### Update or disable project setup

Stage and apply a project runtime update with the [project upgrade adapter](installers/multiclient/README.md#update-or-roll-back-an-installed-project). Review the update plan before applying it. Keep the stage directory for recovery and rollback.

To disable one project's managed setup, stage and apply a disable plan with the [project setup adapter](installers/multiclient/README.md#disable-one-project). The adapter removes unchanged managed skill folders, restores the prior instruction bytes, and retains the runtime and lockfile. It preserves owner-edited skill copies.

For portable ChatGPT workspace command files and the manual terminal handoff, see [ChatGPT command guidance](docs/chatgpt-controls.md). This repository does not publish to a workspace or change workspace settings.

## Technical details

### Engineering operation launcher

[Engineering harness](docs/harness.md) gives operator commands for procedure registration, rollback, scoped VPN confirmation and optional model dispatch. From an installed project, inspect current policy and active operations with the project helper:

```sh
python -B .engineering-skills/run.py scripts/eng_sk.py inspect
```

From the Engineering Skills checkout, run `uv run --locked python -B scripts/eng_sk.py inspect`.

### Associative Memory and Retrieval Module

The Associative Memory and Retrieval Module follows links between existing records to identify candidate prior decisions, results and evidence for the current task. Scoped recall uses `recall_projection`; stage checks use `stage_kb_impacts` and `affected_stages` to identify changed dependencies and affected stages. The module preserves competing records and marks reuse `UNKNOWN` when required evidence is missing. A candidate reference grants no execution authority. See [task status and scoped recall](docs/harness.md#read-task-status-and-scoped-recall) for caller inputs, status output and reference expansion.

### Profiles

Choose a role from the [13-profile catalogue](profiles/README.md). For direct profile routing from the Engineering Skills checkout, use:

```sh
uv run --locked python -B scripts/package.py route mechanical-engineer
```

The command returns `mode: wait`. Add `--mode discussion` to load the discussion procedure or `--mode local-retrieval` to load Knowledge Search. See [package commands and configuration](contracts/package.md).

### Skills

1. [Engineering discussion](skills/engineering-discussion/SKILL.md) investigates a question with the selected profile and identifies evidence for a decision.
2. [Engineering writing](skills/engineering-writing/SKILL.md) gives the shared format for plans, reports, summaries and technical replies.
3. [Engineering format](skills/engineering-format/SKILL.md) renders records such as requirements, decisions and verification reports from templates.
4. [Feature tolerances](skills/feature-tolerances/SKILL.md) records undefined and specified tolerances, preserves proposals separately and compares scalar observations with sourced limits.
5. [Knowledge search](skills/knowledge-search/SKILL.md) finds versioned procedures and checklists, then evaluates project observations against their source records.
6. [Knowledge curation](skills/knowledge-curation/SKILL.md) registers approved publisher material and builds and checks candidate snapshots for local use.
7. [Verified improvement](skills/verified-improvement/SKILL.md) records project-local decisions, failures and tests in a private logbook.
8. [Engineering controlled language](skills/engineering-controlled-language/SKILL.md) reviews authored English, runs located checks and inventories release review. See the [controlled-language operator guide](docs/controlled-language.md).
9. [Engineering router](skills/engineering-router/SKILL.md) loads before the other package skills and selects them for a request.
10. [Software engineering](skills/software-engineering/SKILL.md) selects software methods from the knowledge base with the software engineer profile and keeps each code fact with its file, line and commit.

The routing patch replay in Verified Improvement requires an original package from before the `route` command existed and a reviewed patch that introduces it.

### Knowledge search and project data

Knowledge Curation and Knowledge Search call the `kb/` commands through the project helper `.engineering-skills/run.py`. The project installer creates that helper and its runtime. The project owner designates the data root in the project configuration. Keep project observations and private editions in project-local storage.

The [multi-client project setup guide](installers/multiclient/README.md) covers project setup, update, rollback and disable. The [native plugin guide](installers/native/README.md) covers native Codex and Claude Code marketplace builds. The [project catalog configuration](kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server) describes read-only knowledge retrieval.

### Dependencies and licensing

The shared Python environment uses `uv.lock`. Run scripts with `uv run`. Do not run `pip` or create another virtual environment. The package declares these dependency constraints and licences:

- `docling>=2.157.0`: MIT.
- `owlrl==7.6.2`: W3C Software and Document License (W3C-20150513).
- `rdflib>=7.6.0`: BSD-3-Clause.

`tokenizers` (`skills/verified-improvement/logbook.py`), `openseespy` (`benchmarks/opensees_axial.py`) and `lammps` (`benchmarks/lammps_pair.py`) belong to other skills and do not appear in `pyproject.toml`.

### Examples

#### Check a bore diameter

1. **Input.** Synthetic inspection value of `20.03 mm` and drawing limits of `19.95–20.05 mm`, inclusive.
2. **Instruction.** “Use Feature Tolerances to record the drawing limits and inspection value, then run the scalar comparison.”
3. **Expected result.** `WITHIN` for the supplied diameter. See the [scalar record and checker](skills/feature-tolerances/SKILL.md#scalar-record-and-operation).

#### Review verification readiness

1. **Input.** NASA verification preparation checklist `R-SEH-VERIFY-READY`, revision 1, snapshot `nasa-base-03`. Synthetic facts are article `unit A`, plan `VP-9/3`, and article availability `true`.
2. **Instruction.** “Use Knowledge Search to evaluate the pinned checklist for product verification preparation with these facts.”
3. **Expected result.** `UNKNOWN` at `procedure_approved`. Request the procedure approval record. See the [encoded procedure example](skills/knowledge-search/SKILL.md).

#### Record a test in a private project logbook

1. **Input.** An initialized private logbook and a synthetic test result.
2. **Command.** From the directory containing the skill files and initialized `project-log`, append the result:

   ```sh
   echo '{"kind":"test","author":"tester","project":"project-A","case":"case-1","component":"intake","text":"Synthetic replay passed.","outcome":"pass"}' |
     uv run python -B skills/verified-improvement/logbook.py project-log append
   ```

3. **Expected result.** A stable `segment:ordinal` reference to the saved test record. See [logbook setup and commands](skills/verified-improvement/SKILL.md#project-local-log-for-skill-development).

### Related projects and sources

Search the [CAD Models catalogue](https://leomrocha.github.io/cad-models/) for reusable parts, assemblies and drawings. Use the [3D CAD Modeling guides](https://leomrocha.github.io/3d-cad-modeling/) to inspect drawings, build geometry or translate model files.

[Engineering Skills website](https://leomrocha.github.io/engineering-skills/)

[Bibliography and project inspirations](BIBLIOGRAPHY.md) · [Roadmap and direction](ROADMAP.md)

Use [manual validation](MANUAL-VALIDATION.md) for the recorded arithmetic review and software benchmark checks. The [source register](SOURCE-REGISTER.md) identifies source material and attribution.

### License

Use the [MIT license](LICENSE). See the [source register](SOURCE-REGISTER.md) for attribution and original sources.
