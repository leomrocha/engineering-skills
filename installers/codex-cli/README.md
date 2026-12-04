# Engineering Skills — Codex CLI setup reference candidate

This is a private review candidate built from Engineering Skills 0.5.23. It does not replace that release and it does not change its SQLite database or source archives. The adapter is limited to Codex CLI project setup. No hook or global setting is installed.

## Scope and dependency ownership

The seven existing skills remain their own install units. `engineering-writing` is text only. `engineering-format` and `feature-tolerances` have self-contained Python standard-library scripts. `engineering-discussion` has Markdown procedures and uses the shared runtime only when its procedure routes or queries the knowledge base. `knowledge-search` and `knowledge-curation` need the bound Python runtime and common SQLite database for KB work. `verified-improvement` has local scripts and package validation requirements; tokenizer/SQLite options are conditional on the selected log operation. Provider/tool mentions in references (including OpenSees and LAMMPS) do not install or authorize those providers.

The candidate fixes `knowledge-search` commands that assumed the source checkout was the working directory. The project helper `.engineering-skills/run.py` verifies the bound package version and database SHA-256, sets `ENGINEERING_SKILLS_RUNTIME`, then runs only a relative file inside that runtime. Project/private data stays outside the versioned common runtime. A missing runtime or digest mismatch stops KB calls; it does not fabricate records. Text-only procedures remain usable.

Node.js and npm are needed only for the skills CLI setup/restore. Python 3 is needed only for selected scripts/runtime operations. The official CLI is pinned to `skills` 1.10.0 in `tooling/package-lock.json`; install it with telemetry disabled:

```sh
cd tooling
DISABLE_TELEMETRY=1 npm ci
node node_modules/skills/bin/cli.mjs --version
```

## Prepare the runtime from the repository

From the repository root, build and extract the common package into a new temporary directory:

```sh
runtime_build=$(mktemp -d)
python3 -B scripts/package.py build "$runtime_build/engineering-skills.zip"
python3 -m zipfile -e "$runtime_build/engineering-skills.zip" "$runtime_build/runtime"
```

From `installers/codex-cli`, add `--runtime "$runtime_build/runtime"` to the stage command below. In the extracted candidate archive, the adapter defaults to the bundled runtime under `release/engineering-skills`.

## One project setup

Choose a disposable or owner-approved project. The stage directory must be outside that project and outside Codex instruction discovery. Staging copies the pinned runtime and prints a one-time plan ID; it does not edit the project. Review the plan and approve that exact ID before apply:

```sh
python adapter/setup.py stage --project /path/to/project --stage-dir /tmp/engineering-skills-stage --skill knowledge-search
cat /tmp/engineering-skills-stage/plan.json
python adapter/setup.py apply --stage-dir /tmp/engineering-skills-stage --approval PLAN_ID --cli /path/to/tooling/node_modules/skills/bin/cli.mjs
```

Omit `--skill` to select all seven existing skills. Apply uses the official CLI with `--agent codex --copy`; it writes the project lockfile. It preflights path, symlink and skill collisions before project writes, checks the database digest, preserves existing `AGENTS.md` text and existing unrelated skills/lock entries, and rolls back files created by this apply if the CLI fails. It does not set global scope. The user owns the installed files and any project-specific changes.

A project binding at `.engineering-skills/binding.json` records the runtime path relative to the project, package version, database SHA-256, scope, client and selected skills. Fresh Codex sessions discover the project `AGENTS.md` chain. Verify in a fresh session by asking a plain engineering task and checking the observed startup and routing behavior. Do not treat direct router tests as agent tests.

## Reinstall, update, rollback, disable

To restore the official lockfile, from the project root run:

```sh
DISABLE_TELEMETRY=1 node /path/to/skills/bin/cli.mjs install --agent codex --copy --yes
```

Keep each runtime version at its versioned path. To upgrade, stage a new runtime and review its digest/plan before installing; retain the previous runtime until its rollback test passes. Do not reuse a version path with different bytes. If an installed skill directory has owner edits, compare and preserve it before asking the CLI to replace/remove it. Use `python adapter/remove.py --project /path/to/project --cli /path/to/skills/bin/cli.mjs [--skill NAME]` for a preview; add `--apply` only after reviewing the exact paths. This guard compares each installed skill tree with the pinned runtime, and calls the official CLI to remove only unchanged copies. Modified/missing/symlinked copies are preserved; unrelated skill and lockfile entries remain. When no Engineering Skills copy remains, it removes only the exact unchanged managed block from `AGENTS.md`; edited blocks and all owner text are preserved. The versioned runtime and binding are retained for rollback. Global (`-g`) and session-only scopes are not tested or enabled here.

## Runtime checks

From any project directory, use the absolute helper path recorded from the loaded project root rather than assuming the installed skill directory is the runtime root:

```sh
python -B /path/to/project/.engineering-skills/run.py scripts/package.py route mechanical-engineer --mode local-retrieval
printf '%s\n' '{"term":"NASA","snapshot":"nasa-base-03"}' | python -B /path/to/project/.engineering-skills/run.py kb/resources.py discover
python -B /path/to/project/.engineering-skills/run.py kb/catalog.py find --method exact R-SEH-NTRS-C4-ORDERED
```

An owner-authorized private database path must be explicit and outside the common runtime. Retrieval, skill installation, and discovery do not authorize engineering actions.

## Files

- `release/engineering-skills/`: complete candidate runtime/skill package derived from 0.5.23; unchanged DB bytes.
- `adapter/setup.py`: stage/apply orchestrator around the official CLI, not a skill-copying installer.
- `adapter/remove.py`: preview/apply guard around official CLI removal; modified skill trees are kept.
- `adapter/run.py`: project-local runtime binding and digest check.
- `adapter/AGENTS.fragment.md`: project startup text.
- `adapter/COMPATIBILITY.md`: documented/tested/untested matrix.
- `SKILL-DEPENDENCIES.md` and `preimplementation-skill-inventory.json`: pre-change dependency inventory for all seven existing skills.
- `tests/`: disposable project fixtures and repeatable tests.
- `receipts/` in the candidate archive contains the observed command output and result records.

See `DESIGN-CONTRACT.md`, `SKILL-DEPENDENCIES.md`, `REFERENCES.md`, `fixtures/scenarios.json`, for the review basis. The candidate archive includes the verification report.
