# Build local Engineering Skills marketplaces

[Engineering Skills](../../README.md) › [Setup and client controls](../../DOCUMENTATION.md#setup-and-client-controls)

From the Engineering Skills checkout, build a marketplace for one selected host in a new directory outside the checkout:

```sh
uv run --locked python -B installers/native/build.py HOST DESTINATION
```

Set `HOST` to `codex` or `claude`. The builder stages the host manifest, router and shared skill instructions, and MCP registration. It writes no client configuration.

### Replace a registered local Codex plugin

Build the candidate outside the checkout with `--marketplace-name NAME` matching the registered local marketplace. Preserve its build options, including `--command-skills` when the installed package provides those commands. The installer requires the candidate to keep the current MCP registration.

```sh
uv run --offline --no-sync python -B installers/native/build.py install-codex REGISTERED_SOURCE \
  --staged-marketplace CANDIDATE
```

The installer verifies the Codex profile's exact local source. Use `--codex-home PROFILE` for a disposable profile. The helper replaces only the Engineering Skills package at the registered source and invokes Codex's local plugin installer. The receipt gives the rolling previous source path for rollback. If installation fails or the receipt cannot be verified, the helper restores the source package. The helper restores the previous cache from its snapshot when validation fails. A cache entry with conflicting bytes is retained for inspection.

Codex may retire the previous cache directory during replacement. If it leaves the verified previous version behind, the helper checks the new receipt and the full installed package digest. It removes a verified duplicate of the saved source or moves the other verified prior caches to private recovery and gives their paths in the receipt. The operation preserves other marketplace entries, products and project runtimes. Unsafe cache entries or a mismatched source require review. Restart Codex after a successful replacement.

A Claude build holds each file of `engineering-package.json`. Its skills find each script that they name, with the modules of `harness/` and `kb/` that the script imports. The plugin folder is a package root: `scripts/bind_runtime.py` of a skill accepts it as `--runtime`. The package lists no database. The reply of the build gives the relative links without a target in `broken_links`.

A Claude build also holds these files:

- `bin/eng_sk`: the same script as the user launcher of `activate_local.py`. Claude Code adds `bin/` of an enabled plugin to the `PATH` of its shell tool.
- `agents/dreamon-helper.md`, `agents/knowledge-search.md`, `agents/engineering-review.md` and `agents/software-engineering.md`: agent definitions from `installers/native/claude_agents/`. No definition names a model. Each one except `dreamon-helper` gives no permission and names the skill that it follows. `dreamon-helper` answers one DreamOn assignment with read tools, the `engineering-knowledge` server, Bash for the two commands of the assignment, and `Write` and `Edit` for a correction in `tmp/ASSIGNMENT_ID/`. It makes no commit. `knowledge-search` and `engineering-review` have read tools, `Skill` and the `engineering-knowledge` server.
- the `eng_sk_*` command skills with `disable-model-invocation: true` in the frontmatter. The user starts them as commands. The frontmatter key tells Claude Code to keep them out of the model context.

Claude builds include `hooks/hooks.json` and `hooks/session_start.py`. The script reads `skills/engineering-router/SKILL.md` and returns it as `SessionStart` additional context. When the project has a recorded task, the open tasks, each different cause of a failure and the counterexamples follow the router. The list gives no permission to resume a task. [Recover the work of an earlier session](../../docs/harness.md#recover-the-work-of-an-earlier-session) The build does not provide a host delivery receipt.

Codex builds omit `SessionStart` by default. Add `--session-hook` to include the in-plugin Codex handler and its required runtime files:

```sh
uv run --locked python -B installers/native/build.py codex DESTINATION --session-hook
```

Use `--no-session-hook` to explicitly omit the plugin-owned hook when the project-owned handler supplies SessionStart. Select one owner per event.

Codex CLI `0.179.0` injected zero router bodies from untrusted project or plugin hooks. The verification records `UNKNOWN` for trusted host delivery and desktop delivery. The project-owned hook is the preferred route for the current Engineering Skills installation. A direct adapter check does not establish host delivery.

A Claude build registers `UserPromptSubmit`, `PostToolUse`, `PostToolUseFailure`, `Stop` and `SubagentStart`, and `PreToolUse` for the [command hook](../../docs/harness.md#command-hook). `--no-prompt-hook` leaves these six out. A Codex build registers `UserPromptSubmit`, `PostToolUse` and `Stop` only with `--prompt-hook`.

Each of the first five Claude commands is the launcher with the argument `hook`, followed by `|| exit 1`. Exit code 2 of a Claude Code hook blocks the prompt or the stop. With `|| exit 1`, a launcher failure gives a non-blocking hook error. For `SubagentStart` the launcher returns `hookSpecificOutput.additionalContext`, or no output.

This package sets no time limit of its own for a hook. Each Claude hook except `PreToolUse` has the `timeout` 2147483 seconds, because the client applies its own default to a hook without a value. A client timer holds at most 2^31 - 1 milliseconds. A greater delay overflows and ends at once.

The measurement is the median and the maximum of 5 runs in an empty project, on a macOS computer with a load average of 7.8:

- `SessionStart`: median 0.52 s, maximum 0.58 s.
- `UserPromptSubmit`: median 0.81 s, maximum 1.23 s.
- `PostToolUse`: median 0.54 s, maximum 0.58 s.
- `PostToolUseFailure`: median 0.46 s, maximum 0.47 s.
- `Stop`: median 0.59 s, maximum 0.66 s.
- `SubagentStart`: median 0.76 s, maximum 0.83 s, load average 9.4.

`PreToolUse` starts `hooks/command_hook.sh` with the time limit 5 seconds. `build.py` writes this file from `harness/command_rules.json`. The file reads the event in the shell and starts Python only for a command with the words of a rule. 300 recorded commands took 21 ms at the median and 108 ms at the 95th percentile, on a macOS computer with a load average of 31. The brackets and `exit 0` in its hook command let the command of the agent run after a missing or damaged file and after a fault.

`UserPromptSubmit` routes direct prompt commands and supplies submission events. The tool and stop callbacks supply evidence when the host delivers them and the project enables capture. Select one owner for each event. Local capability evidence comes from the embedded event schemas in Codex CLI `0.180.0` and the hook event descriptions in Claude Code `2.1.241`. [Observe failures in Engineering Skills](../../docs/failure-observation.md)

For a dedicated session, pass `--session ID` to `installers/native/launch.py mcp` or `installers/native/launch.py actions` at startup. Both services use that Engineering Skills control session for the entire connection. Omit the option for shared registrations. A connection ID in the [transport evidence](../../docs/wave-events.md) identifies a service invocation even without a session.

The MCP registration launches the existing Python environment through `uv run --no-sync --offline --no-cache`. The launch uses no persistent uv cache or network package resolution. The MCP registration runs the current Engineering Skills checkout in place. Its launcher looks for a project runtime binding in the client’s current directory and its ancestors. A project binding selects the same common runtime for either client. Without a project binding, the launcher uses the official databases from the source checkout. Keep the source checkout accessible. Keep database and private edition permissions at their existing paths.

Each reply of `build.py` holds `postgresql`: `driver` is the version of `psycopg` in the environment of the MCP registration, and `install` is the command that adds it. An empty `driver` has a `reason`. A project that reads a [team workspace](../../docs/workspace.md) needs this driver. SQLite files need none. The option `--postgresql` runs the command `install` after the build or the installation. A failure of this command gives exit code 2 and keeps the plugin. Correct the named cause, and run the command `install`. `--postgresql-seconds` sets the time limit, and 0 sets no limit.

## Install or replace the local Claude Code plugin

Register the marketplace once with `claude plugin marketplace add REGISTERED_SOURCE`. Build the candidate outside the checkout with the same `--marketplace-name`. For a package outside the checkout, `--checkout CHECKOUT` names the checkout whose launcher the plugin starts. Then run:

```sh
uv run --offline --no-sync python -B installers/native/build.py install-claude REGISTERED_SOURCE \
  --staged-marketplace CANDIDATE
```

The installer checks that Claude Code registers `REGISTERED_SOURCE` as a directory marketplace and that the candidate keeps the marketplace manifest and the MCP registration. It replaces the package folder with two renames. It runs `claude plugin marketplace update` for this marketplace and then `claude plugin update` in each scope that holds the plugin. Without an installation it installs the plugin in the user scope. A disabled plugin stays disabled. A project or local installation whose project folder is absent stays as it is. The receipt lists it in `skipped`.

Claude Code keeps the cache of an unchanged version. For a rebuild with the same version, the installer runs `claude plugin uninstall --keep-data` and `claude plugin install`. It compares the digest of each installed folder with the digest of the source. The installer reads the record files of Claude Code and writes none of them.

The receipt gives `old_version`, `version`, `installations`, `skipped`, `user_skill_copies`, `prior_source` and `recovery`. `recovery` is the command that installs the previous source again. A second run with the same candidate keeps `prior_source`. Without a kept source, `prior_source` and `recovery` are empty.

```sh
uv run --offline --no-sync python -B installers/native/build.py install-claude REGISTERED_SOURCE --restore
```

If a command fails or the digest differs, the installer restores the source package and the prior installed version. If that restore fails too, the message names the folder that holds the snapshots.

On `SIGTERM`, `SIGHUP` and `SIGINT` the installer does the same restore. `SIGKILL` or a power loss stops the installer before the restore. The next replacement then stops and names each source folder in `.engineering-skills-recovery/`. Put the wanted folder at `plugins/engineering-skills`, move the other folders out of `.engineering-skills-recovery/`, and run the command again.

`disable-model-invocation` applies to the plugin copies only. A separate copy of an `eng_sk_*` skill in `~/.claude/skills/` keeps its description in the model context. `user_skill_copies` lists these folders. The installer changes none of them.

Without `--staged-marketplace`, `install-claude` installs or updates from the registered source as it is. Use `--claude-home PROFILE` for a disposable profile. It sets `CLAUDE_CONFIG_DIR` for each `claude` command. Restart Claude Code after an installation.

## Install one commit

One command exports a commit, adds the commit hash to the version, builds the package and installs the project runtime and the registered Claude Code plugin. It then starts the installed program once as a check. Run it in the project:

```sh
uv run --offline --no-sync python -B installers/native/install_commit.py COMMIT
uv run --offline --no-sync python -B installers/native/install_commit.py --return
```

The installed version names the commit, for example `1.2.003-0a1b2c3d`. The package files come from the commit. The working tree supplies the installer program only. Two builds of one release have no order, so each one can replace the other. The plugin starts the launcher of the checkout, as each other build does.

`--return` restores the previous project runtime and plugin. The installer keeps each earlier runtime folder so a running program can continue to use it. The reply gives the version before and after.

The installer keeps the receipt and upgrade stage together under `${XDG_STATE_HOME}/engineering-skills/installations/PROJECT_KEY/VERSION/`. `PROJECT_KEY` identifies the user and the project path. The installer uses `~/.local/state` when `XDG_STATE_HOME` is absent or cannot provide a direct, owner-private directory outside the project. If both locations fail, the installer reports the reasons before changing the project runtime. Keep `receipt.json`, `stage/plan.json` and `stage/before/` for subsequent returns. The installation reply gives the receipt's full path. The return command checks the configured and default state locations and the earlier `installations/VERSION/` layout in external project state.

A failed runtime check or a stop signal after the update and before the receipt write returns the project runtime to its earlier version. The installer defers stop signals during the project write. A `stage_cleanup` entry in a successful reply gives the path and cause of a remaining copy of installed files. If a forced process stop or power loss leaves `.engineering-skills/update-journal.json`, locate the stage whose `plan.json` names the project and has the same `plan_id` as the journal. Recover the project with that stage and approval before retrying the commit installation. If the upgrade finished but the forced stop prevented the receipt write, use `rollback` with the same stage and approval. The upgrade command verifies the approval and snapshots before restoring files.

```sh
uv run --offline --no-sync python -B installers/multiclient/adapter/project_upgrade.py recover --stage-dir STAGE --approval PLAN_ID
```

`--project PROJECT` selects another project with a runtime binding. `--no-plugin` leaves the plugin as it is. A running session keeps its loaded hooks, skills and agents. A new session loads the new ones.

## Install the project-owned Codex SessionStart hook

Select one owner for each event. Check hook permissions, the active plugin, previous detach receipts and pending automation before registration. Reattach a hook through the [host controls](../../docs/harness.md) if the project already owns a matching detach receipt. The installer cannot grant host trust, change automation settings or confirm delivery.

Use `preview --project-only` for one project. Supply a new stage directory under an existing directory inside that project. For `SessionStart`, first verify the [project runtime binding](../multiclient/README.md), helper and router. To activate the prompt, tool result and stop callbacks, use `--hook-project`. A project with a version 1 prompt ownership receipt gains the supported callbacks during the next approved prompt activation. The stage keeps the older hooks file and ownership receipt for exact rollback. A prompt hook can use the checkout directly when no binding exists. To include SessionStart, supply both options with the same project path.

```sh
uv run --offline --no-sync python -B installers/native/activate_local.py \
  --stage /path/to/project/hook-stage preview --project-only --session-hook-project /path/to/project
uv run --offline --no-sync python -B installers/native/activate_local.py \
  --stage /path/to/project/hook-stage apply --approval APPROVAL_VALUE
```

When an upgrade changes only the launcher bytes for an existing version 2 prompt receipt, supply the original project-only activation directory and its approval value. Use the activation that wrote the current prompt receipt. A later startup-only activation cannot prove prompt ownership.

```sh
uv run --offline --no-sync python -B installers/native/activate_local.py \
  --stage /path/to/project/upgrade-stage preview --project-only --hook-project /path/to/project \
  --previous-activation /path/to/project/original-stage ORIGINAL_APPROVAL
```

The installer checks the private original plan, application records and receipt against the project, owner, callback commands and original launcher digest. The project binding and its runtime copy must confirm the new launcher. The preview lists only the prompt receipt when the callbacks match. Apply the new approval with the new stage. Ordinary activation still requires the current launcher digest. If proof fails, preserve the existing hooks and recover the original activation records before retrying. Rollback restores the previous receipt. That receipt requires the previous launcher for ordinary operation.

Check `plan.json` before applying. The project-only plan limits changes to `.codex/hooks.json` and the selected ownership receipts under `.engineering-skills/`. The installer saves approval evidence and recovery data in the stage. It locks the project directory while writing. It leaves the user launcher, its permissions, the shared activation lock and installed skills alone. Without `--project-only`, preview also considers the user launcher. The launcher passes `/eng_sk_dreamon` arguments individually, including the area controls and explicit repetition options.

```mermaid
flowchart LR
    A[Project hook preview] --> B{One owner and valid runtime?}
    B -->|No| C[Keep prior registration]
    B -->|Current launcher| D[Inspect project targets and approval]
    B -->|Launcher upgrade| H{Original activation and new launcher match?}
    H -->|No| C
    H -->|Yes| D
    D --> E[Lock project and recheck inputs]
    E -->|Drift| C
    E -->|Match| F[Write hooks and receipts]
    F --> G[Check host delivery after reload]
```

The installer rechecks ownership, runtime inputs, capture configuration, legacy automation and DreamOn stage settings before it changes the project. The settings check detects drift. Check active and pending workers separately. If another handler owns the event, retain that handler and inspect its registration. If settings change after preview, inspect the new inputs and create a fresh preview. Never remove a target from the plan by hand. If an interruption leaves some targets in their approved state, inspect the stage receipt and resume the same approval only while its inputs still match.

Copy `APPROVAL_VALUE` from the `approval` field in the `preview` output. Use the same stage directory and approval value to roll back. After a runtime upgrade, preview and apply activation again so the hook records the updated router digest. Before rolling back that runtime, roll back activation first. In the project, inspect owner, permission, registration, trust, expected digest and recovery with `python -B .engineering-skills/run.py scripts/eng_sk.py control '/eng_sk_hook session status'`. Open Codex `/hooks` and review and trust the exact hook definition. Review it again after its hash changes. Start a fresh CLI session after registration or trust changes. Restart Codex desktop after changing local plugin files. Record delivery only from a model request containing the expected router text and digest. Current trusted host delivery is `UNKNOWN`.

Plugin format references are the [Codex plugin documentation](https://developers.openai.com/codex/plugins) and the [Claude Code plugin reference](https://code.claude.com/docs/en/plugins-reference). Use each host’s own installation scope and plugin controls. Host acceptance requires a successful native installation and observed MCP calls from the installed plugin. A generated marketplace plus a direct MCP stream verifies only its package and shared entry point.

## Choose the Codex command discovery layout

The project layout copies the command entries under `.agents/skills/` through the reviewed project installer. For an existing code-only binding, stage a project upgrade with `--command-skills`. The ordinary native marketplace carries the engineering procedure skills. Use `--command-skills` on the Codex marketplace builder only when selecting the separate plugin layout. Use `--no-command-skills` on the project upgrade to remove its owned command entries before switching layouts. The installer preserves unrelated skills and lock entries.

The Codex marketplace builder adds the prompt and observation callbacks only with the explicit `--prompt-hook` option. `--session-hook` adds plugin-owned Codex SessionStart. The harness `/eng_sk_hook session on` and `off` control router injection for either layout. For the project-owned prompt registration, `attach` and `detach` apply to its verified set of callbacks together. Open a new client session or reload and record the actual prefix and picker observations.

For the ChatGPT workspace files and local terminal handoff, see [ChatGPT command guidance](../../docs/chatgpt-controls.md).
