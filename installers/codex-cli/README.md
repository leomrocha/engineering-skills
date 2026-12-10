# Engineering Skills — Codex CLI setup reference candidate

The Engineering Skills 0.5.24 controlled-language candidate 3 uses the 0.5.23 common SQLite database and the Codex CLI project setup adapter. The adapter installs project skills and the local runtime with hooks disabled.

## Scope and dependency ownership

The eight skills are separate install units. `engineering-writing` is text only. `engineering-format` and `feature-tolerances` have self-contained Python standard-library scripts. `engineering-discussion` has Markdown procedures and uses the shared runtime only when its procedure routes or queries the knowledge base. `knowledge-search` and `knowledge-curation` need the bound Python runtime and common SQLite database for KB work. `verified-improvement` has local scripts and package validation requirements; tokenizer/SQLite options are conditional on the selected log operation. Provider/tool mentions in references (including OpenSees and LAMMPS) do not install or authorize those providers.

The candidate fixes `knowledge-search` commands that assumed the source checkout was the working directory. The project helper `.engineering-skills/run.py` verifies the bound package version, sets `ENGINEERING_SKILLS_RUNTIME`, then runs only a relative file inside that runtime. When the database SHA-256 differs from the value `installed_kb_sha256` of the binding, the helper writes the INFO line `database changed since install` and runs the command. Project/private data stays outside the versioned common runtime. A missing runtime stops KB calls; it does not fabricate records. Text-only procedures remain usable.

Node.js and npm are needed only for the skills CLI setup/restore. Python 3 is needed only for selected scripts/runtime operations. The official CLI is pinned to `skills` 1.10.0 in `tooling/package-lock.json`; install it with telemetry disabled:

```sh
cd tooling
DISABLE_TELEMETRY=1 npm ci
node node_modules/skills/bin/cli.mjs --version
```

For the controlled-language candidate, follow the [controlled-language operator guide](../../docs/controlled-language.md). Writing and Discussion include the text-only review procedure. The explicit local helper uses Python 3 and the project binding. Private snapshots and rights records stay in the project. Codex CLI project setup leaves hooks disabled.

## Prepare the runtime from the repository

From the repository root, build and extract the common package into a new temporary directory:

```sh
runtime_build=$(mktemp -d)
uv run python -B scripts/package.py build "$runtime_build/engineering-skills-0.5.24-controlled-language-candidate.3.zip"
uv run python -m zipfile -e "$runtime_build/engineering-skills-0.5.24-controlled-language-candidate.3.zip" "$runtime_build/runtime"
```

From `installers/codex-cli`, pass `--runtime "$runtime_build/runtime"` when staging. If running the adapter from the extracted candidate, use the extraction root as `--runtime`.

## One project setup

Choose a disposable or owner-approved project. The stage directory must be outside that project and outside Codex instruction discovery. Staging copies the pinned runtime and prints a one-time plan ID; it does not edit the project. Review the plan and approve that exact ID before apply:

```sh
uv run python adapter/setup.py stage --project /path/to/project --stage-dir /tmp/engineering-skills-stage --runtime "$runtime_build/runtime" --skill knowledge-search
cat /tmp/engineering-skills-stage/plan.json
uv run python adapter/setup.py apply --stage-dir /tmp/engineering-skills-stage --approval PLAN_ID --cli /path/to/tooling/node_modules/skills/bin/cli.mjs
```

Omit `--skill` to select all eight skills. Apply uses the official CLI with `--agent codex --copy`; it writes the project lockfile. It preflights path, symlink and skill collisions before project writes, writes an INFO line when the staged database checksum changed since staging, preserves existing `AGENTS.md` text and existing unrelated skills/lock entries, and rolls back files created by this apply if the CLI fails. It does not set global scope. The user owns the installed files and any project-specific changes.

A project binding at `.engineering-skills/binding.json` records the runtime path relative to the project, package version, database SHA-256 at install (`installed_kb_sha256`), install time in UTC (`installed_at`), scope, client and selected skills. The runtime folder checksum leaves out the database file. Fresh Codex sessions discover the project `AGENTS.md` chain. Verify in a fresh session by asking a plain engineering task and checking the observed startup and routing behavior. Do not treat direct router tests as agent tests.

## Reinstall, update, rollback, disable

To restore the official lockfile, from the project root run:

```sh
DISABLE_TELEMETRY=1 node /path/to/skills/bin/cli.mjs install --agent codex --copy --yes --frozen-lockfile
```

Keep each runtime version at its versioned path. To upgrade, stage a new runtime and review its digest/plan before installing; retain the previous runtime until its rollback test passes. Do not reuse a version path with different bytes. If an installed skill directory has owner edits, compare and preserve it before asking the CLI to replace/remove it. Use `uv run python adapter/remove.py --project /path/to/project --cli /path/to/skills/bin/cli.mjs [--skill NAME]` for a preview; add `--apply` only after reviewing the exact paths. This guard compares each installed skill tree with the pinned runtime, and calls the official CLI to remove only unchanged copies. Modified/missing/symlinked copies are preserved; unrelated skill and lockfile entries remain. When no Engineering Skills copy remains, it removes only the exact unchanged managed block from `AGENTS.md`; edited blocks and all owner text are preserved. The versioned runtime and binding are retained for rollback. Global (`-g`) and session-only scopes are not tested or enabled here.

## Runtime checks

From any project directory, use the absolute helper path recorded from the loaded project root rather than assuming the installed skill directory is the runtime root:

```sh
uv run python -B /path/to/project/.engineering-skills/run.py scripts/package.py route mechanical-engineer --mode local-retrieval
printf '%s\n' '{"term":"NASA","snapshot":"nasa-base-03"}' | uv run python -B /path/to/project/.engineering-skills/run.py kb/resources.py --db /path/to/project/.engineering-skills/runtime/VERSION/kb/engineering/engineering.sqlite3 discover
uv run python -B /path/to/project/.engineering-skills/run.py kb/catalog.py --db /path/to/project/.engineering-skills/runtime/VERSION/kb/engineering/engineering.sqlite3 find --method exact R-SEH-NTRS-C4-ORDERED
```

An owner-authorized private database path must be explicit and outside the common runtime. Retrieval, skill installation, and discovery do not authorize engineering actions.

## Files

- Extracted candidate root: manifest-listed runtime, skills, installers and common SQLite database.
- `adapter/setup.py`: stage/apply orchestrator around the official CLI, not a skill-copying installer.
- `adapter/remove.py`: preview/apply guard around official CLI removal; modified skill trees are kept.
- `adapter/run.py`: project-local runtime binding; INFO line on a database change.
- `adapter/AGENTS.fragment.md`: project startup text.
- `adapter/COMPATIBILITY.md`: documented/tested/untested matrix.
- `SKILL-DEPENDENCIES.md` and `preimplementation-skill-inventory.json`: pre-change dependency inventory for all eight skills.
- `tests/`: disposable project fixtures and repeatable tests.
- `receipts/` in the candidate archive contains the observed command output and result records.

See `DESIGN-CONTRACT.md`, `SKILL-DEPENDENCIES.md`, `REFERENCES.md`, `fixtures/scenarios.json`, for the review basis. The candidate archive includes the installer fixtures.

The installer metadata names the external candidate SHA-256 receipt alongside the archive. From the archive directory run `sha256sum -c engineering-skills-0.5.24-controlled-language-candidate.3.zip.sha256` before extracting. Earlier hashes are labeled in `CANDIDATE.json`.
