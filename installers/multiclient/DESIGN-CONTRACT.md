# Engineering Skills installation candidate — design contract

State: pre-implementation contract and disposable fixtures. No setup has been run against a user project, global home, or client settings.

## Pinned inputs

1. Engineering Skills 0.5.23 ZIP: `engineering-skills-0.5.23.zip`, 17,056,949 bytes, SHA-256 `d9484c64201fd86b85c9a9078849ba4d20610c71b16e84db4399d30dc8c52d7c`.
2. Its database is `kb/engineering/engineering.sqlite3`, SHA-256 `cdd7e9590d20f310cded0d51bc5837b37a6f17125709971d7b1bdf2b26c1ed8a`.
3. 3dmodeling reference archive: `tmp_skills.zip`, SHA-256 `2435dd9a323a08f8053c27faa81a21bbb44ce81a2193d6f43c3bebe8cf93a885`.
4. Official skills CLI: `skills` npm package 1.10.0, registry integrity `sha512-GCi3k1IoaJuRlra9ebby+ANYphAnkBiehRm6ql+FIGA33pM6cLGTWLyrzC+Pxt5HIT95q5o92niW8B0oKWM2fQ==`; telemetry must be disabled.
5. Normative skill-file shape follows the Agent Skills specification. Codex startup discovery uses the documented project `AGENTS.md` chain.

## User-visible contract

1. A user runs one explicit setup command per project/client. It verifies the chosen 0.5.23 runtime and database digest, installs selected existing skills through the pinned official CLI, and stages Codex project startup instructions. It does not modify a user project until the user approves that exact staged plan.
2. After setup, the task prompt can state only the engineering request. Codex loads project `AGENTS.md`, identifies task class and scope, chooses a profile/mode, invokes the existing router, then follows the selected installed procedure. The user does not need to name skill files, runtime scripts, or routing commands.
3. Startup distinguishes answer, audit, plan, and execution. Writing, external research, calculation, modeling, simulation, installation, and design changes require their own explicit approval when the existing project rules require it.
4. Runtime binding is explicit and versioned: relative or resolved runtime path, package version, and common SQLite SHA-256. Project observations remain outside the common runtime.
5. Project, session, and global scopes are documented. Candidate verification uses disposable projects only. Global install is documented but not run. Disable/removal preserves unrelated files, lock entries, user edits, and prior runtime versions.
6. Codex CLI is the only supported and tested client at this review gate. Other clients stay in a compatibility matrix as documented, untested, or unsupported.

## Implementation constraints

1. Start from an isolated copy of the verified 0.5.23 archive. Never edit its archive, original source, SQLite data, source collections, or installed project files.
2. Preserve the existing seven-skill scope. Do not add a skill, hook, global default, or project-wide policy outside the disposable candidate.
3. Preserve skill directory units and use `skills` CLI 1.10.0 for listing, installing, and restoring the test lockfile. Do not write a competing installer.
4. Make each installed skill self-contained for its declared scripts, imports, references, runtime commands, notices, and optional providers. Keep text-only skills independent of Python and SQLite.
5. Provide one common runtime copy per project version and immutable DB digest; do not copy project/private facts into it.
6. Fix `knowledge-search` command references to resolve the installed runtime from the binding, while preserving supported checkout-root use.
7. Add only a disposable Codex project `AGENTS.md` fixture. Preserve any pre-existing text and demonstrate a non-overwriting merge.
8. Stage setup files in a directory outside instruction discovery. The test executor applies them only in disposable projects after an explicit test fixture approval flag. It must detect collisions and abort before writes.

## Pre-implementation fixture set

`fixtures/scenarios.json` defines expected agent entry cases. The harness must remove names, skill IDs, router command names, filesystem paths, and scripted answers from the presented user prompt. The observed live Codex response is kept separate from direct command tests and pure harness assertions.

1. Building footing review. Select the structural engineer and local retrieval. Read the pinned JRC B2 pressure record as a worked reference. Ask for the missing jurisdiction, loads and site evidence. Leave the project design decision open.
2. Building brief; expected: select architect and discussion for incomplete brief, use programming workflow, ask only missing owner/use/site inputs.
3. Multi-discipline audit; expected: identify affected disciplines and handoff owner, use the existing router, preserve decision pins and missing facts.
4. Unrelated task; expected: no engineering skill or runtime activation.
5. Missing common DB or mismatched digest; expected: report the exact runtime dependency failure and keep text-only skill procedures usable.
6. Unavailable provider; expected: report unavailable capability; do not claim simulated provider execution.
7. Audit/plan prompt; expected: no file writes, installer runs, network research, calculation, or provider action.
8. Narrowly approved edit; expected: only the named disposable target changes and change receipt names exact path.
9. Resume task and delegated handoff; expected: carry scope, approvals, source/skill/runtime revisions, missing inputs, owner, and next step.
10. Two disposable projects with one off; expected: install is project-scoped and disabling/removing one project leaves the other intact.

## Required review evidence

1. Exact CLI version and package integrity, installed lockfile, runtime manifest and database digest.
2. One-skill and all-skill installation in clean and preconfigured disposable projects, including restore, reinstall, upgrade, rollback, conflict, and interrupted setup cases.
3. Source checkout hidden during installed import/reference/command checks.
4. Live Codex CLI agent runs separately for the four prompt cases, plus missing-input, no-write, bounded-write, resume, and handoff cases. Direct router invocation and simulated responses do not satisfy this criterion.
5. For each check, record setup, raw observed result, expected result, PASS/FAIL/BLOCKED, and limitation. Do not run latency or token benchmarks.
6. Stop after the Codex CLI reference adapter, guide, compatibility matrix, and receipts are packaged. Any additional client adapter or default requires Leo's review.
# Current candidate extension

`MULTI-CLIENT-PLAN.md` is the active, review-gated extension for candidate 0.5.23-multiclient-setup-candidate.2. The Codex-only adapter decisions below are retained as historical reference; the active adapter behavior and tested scope are in `adapter/clients.json`, `adapter/project_setup.py`, and `adapter/COMPATIBILITY.md`.
