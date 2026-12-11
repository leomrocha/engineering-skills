# Engineering Skills multi-client project setup

The Engineering Skills 0.5.24 controlled-language candidate 3 includes eight skills and the 0.5.23 common SQLite database. The setup adapter copies the selected skill folders with Python, stores a versioned runtime in the project, and adds guidance to the selected client's project instruction file. See [client compatibility](adapter/COMPATIBILITY.md) for the surfaces and evidence.

## Build the runtime

From the repository root, build a packaged runtime in a separate directory. Keep the installation project, runtime build, and setup stage separate. The setup needs Python only. It needs no Node.js and no Skills CLI.

```sh
uv run python scripts/package.py build /path/to/engineering-skills-0.5.24-controlled-language-candidate.3.zip
unzip -q /path/to/engineering-skills-0.5.24-controlled-language-candidate.3.zip -d /path/to/engineering-skills-runtime
```

The packaged runtime includes one common database. Engineering Writing is text-only. Engineering Format and Feature Tolerances use Python standard-library tools. Knowledge procedures require the project runtime and its pinned SQLite database. Keep project and private observations in separate files.

For the controlled-language candidate, follow the [controlled-language operator guide](../../docs/controlled-language.md). Use the client-specific skill directory for direct Format. Use the project-root helper for local checks, audit and private retrieval. The setup client ID selects the skill directory and instruction file. No controlled-language hook adapter is included.

## Preview and apply project setup

Run from the repository root. Replace the three paths with the project root, a new external stage directory, and the packaged runtime.

```sh
uv run python installers/multiclient/adapter/project_setup.py stage \
  --client codex-cli --project /path/to/project --stage-dir /path/to/setup-stage \
  --runtime /path/to/engineering-skills-runtime --skill engineering-discussion
```

Omit `--skill` to install all eight skills. Inspect the printed plan and `plan.json` for the target paths, current file hashes, selected skills, and runtime and SQLite hashes. After approving the exact plan, use its ID:

```sh
uv run python installers/multiclient/adapter/project_setup.py apply \
  --stage-dir /path/to/setup-stage --approval PLAN_ID
```

Apply copies each selected skill folder from the project runtime into the skill directory of the client. Apply then writes one entry for each skill into `skills-lock.json` (format version 2). Each entry has the keys `source` (the project-relative runtime folder), `sourceType` (`local`) and `tree_sha256` (the checksum of the skill folder). Apply keeps the other entries of `skills-lock.json`.

Add `--adopt-installed` to `stage` when the selected skills already exist in the skill directory of the client, for example from an earlier copy or a Skills CLI install. The plan lists adopted skill directories separately from new writes. Adoption requires skill files that are byte-identical to the runtime skill folders. Approval transfers those copies into project setup management and points their lock entries at the verified project runtime. Apply preserves the adopted files. Disable may remove unchanged adopted copies. A new `stage` and `apply` copies them again from the project runtime.

Open a fresh client session and start with the engineering task. The installed guidance describes role selection, routing, database lookup, and the project's approval boundaries. Codex CLI's `debug prompt-input` displays prompt context. Live qualification requires observing a fresh client use the project instructions, router, skill, or database where the task calls for them.

## Update or roll back an installed project

The project upgrade adapter stages a replacement for all registered clients. It also recognizes the project installed by the preceding [Codex CLI adapter](../codex-cli/README.md). Select a packaged runtime with a `major.minor.patch` version. The new version is the same version or a newer version. A same-version update can adopt a new runtime tree or migrate the legacy Codex setup.

The upgrade compares the database of the current runtime folder with the checksum `installed_kb_sha256` of the binding file. On a difference, the upgrade writes the INFO line `database changed since install` and selects the database of the new runtime folder:

- `update`: the command `update-kbs` (`kb/update_kbs.py`) writes the current database with the new package rows into the new runtime folder. It adds each package row that is new since `installed_at`, updates each row that the user did not change since `installed_at`, keeps each row that the user changed and lists it as a conflict in an INFO line, and adds back no row that the user deleted. The merge deletes no row. After the merge, `update-kbs` checks the table `kb_meaning` of the database with `ontology.marks_upgrade_needed`. For a table `kb_meaning` of an earlier ontology layer, `update-kbs` runs `ontology.create`, and the database gets the current layer. This step deletes no meaning. This step can delete rows of the earlier layer: `drop_removed_tables` drops each table that left the layer. `upgrade_decisions` deletes each lexical form of a form decision that no meaning uses, and each occurrence without a meaning of such a form. `marks.apply` deletes each `kb_vocabulary_gap` row of a record that a term now marks or that left the condition of its case. `hist_record_withdrawal` keeps a copy of each row of a dropped table and of each deleted occurrence. A deleted lexical form gets no copy: the form decision keeps its written form, its normalized form and its language. The binding then records the checksum of the merged database and the next install time that `update-kbs` gives. The upgrade uses `update` when no terminal and no option `--database` give an answer.
- `override`: the new runtime folder gets the package database.
- `leave`: the new runtime folder gets a copy of the current database.

The option `--database update|override|leave` of `stage` gives the answer. Without the option, a run in a terminal asks the user. When the database of the current runtime folder changes after `stage`, `apply` gives the new runtime folder the current database for the choices `update` and `leave`. For the other choices, `apply` writes an INFO line, and the previous runtime folder keeps the current database. When the installed runtime helper `.engineering-skills/run.py` differs from the current runtime helper, the setup and the upgrade install the current runtime helper and write an INFO line.

```sh
uv run python installers/multiclient/adapter/project_upgrade.py stage \
  --project /path/to/project --runtime /path/to/new-runtime \
  --stage-dir /path/to/update-stage
uv run python installers/multiclient/adapter/project_upgrade.py apply \
  --stage-dir /path/to/update-stage --approval PLAN_ID
```

Review `plan.json` before applying. It lists the before and after fingerprints for the managed paths and the old and new runtime and database versions. The preview runs the setup in a disposable copy of the project. The apply operation stops if a reviewed file changed. Keep the stage directory for recovery and rollback.

Run `rollback` with the same stage and approval arguments to restore a completed update. Run `recover` with those arguments to restore an interrupted update before retrying. These commands preserve edits that conflict with the reviewed state and report the path. A legacy Codex installation recorded no original instruction-file bytes. Migration preserves the owner text prefix as stored by that installer, including its newline normalization.

## Disable one project

```sh
uv run python installers/multiclient/adapter/project_setup.py stage-disable \
  --project /path/to/project --client codex-cli --stage-dir /path/to/disable-stage
uv run python installers/multiclient/adapter/project_setup.py apply-disable \
  --stage-dir /path/to/disable-stage --approval PLAN_ID
```

Inspect the disable plan before applying. The adapter removes unchanged managed skill folders with Python, restores the prior instruction bytes, retains the runtime and the lockfile, and preserves owner-edited skill copies. A client with a shared project skill directory must be reviewed with the other client. Session-only behavior depends on the client. The setup adapter operates at project scope.

## Run the installer fixtures

The tests build the package runtime with `scripts/package.py build` in a temporary folder. The variable `ENGINEERING_SKILLS_TEST_RUNTIME` selects a different runtime folder. Set `ENGINEERING_SKILLS_TEST_BASELINE` to an extracted 0.5.23 runtime to exercise an upgrade from 0.5.23. The class `ProjectUpgradeTests` installs the legacy project with the [Codex CLI adapter](../codex-cli/README.md), which uses the pinned Skills CLI. Set `SKILLS_CLI_PATH` to that CLI file for this class. Run from the repository root:

```sh
uv run python -B -m unittest discover -s installers/multiclient/tests -v
```

The fixtures exercise disposable projects. They cover installation paths, reinstall after disable, project isolation, collisions, CRLF instruction preservation, update, rollback, and recovery. [Candidate design and manifest metadata](CANDIDATE.json) records the source version and pins.

The installer metadata names the external candidate SHA-256 receipt alongside the archive. From the archive directory run `sha256sum -c engineering-skills-0.5.24-controlled-language-candidate.3.zip.sha256` before extracting. Earlier hashes are labeled in `CANDIDATE.json`.
