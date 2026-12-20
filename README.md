# Engineering skills

This repository owns engineering personas, discipline procedures and the contracts used to request research, CAD, simulation and review. Choose a profile for the engineering question and a skill for the work you want the agent to do. Project evidence, calculations and decisions stay in the project where the work takes place.

## Engineering operation launcher

[Engineering harness](docs/harness.md) gives the operator commands for procedure registration, rollback, scoped VPN confirmation and optional model dispatch. Run `uv run --offline --no-sync python -B scripts/eng_sk.py inspect` for current project policy and active operations.

## TLDR Install

From your project directory, run:

```sh
npx skills add leomrocha/engineering-skills
```

Choose the skills and AI agent in the installer.

For project startup instructions and SQLite access, follow the [project setup guide](installers/multiclient/README.md). If you start with `npx skills add`, stage setup in the same project with `--adopt-installed` to verify and register the installed copies.

`npx skills add` copies only the skill directories. Knowledge Curation and Knowledge Search call the `kb/` commands through the project helper `.engineering-skills/run.py`. To create that helper and its runtime without the full setup, run from the project root:

```sh
git clone https://github.com/leomrocha/engineering-skills.git PACKAGE_ROOT
uv run python -B .claude/skills/knowledge-curation/scripts/bind_runtime.py --runtime PACKAGE_ROOT
```

Replace `.claude/skills` with the skill directory of the selected agent. `PACKAGE_ROOT` is the path of the cloned repository or of an extracted package. The script reads the package root at this path. The script binds code only. For project KB retrieval, designate the checked-out data root and enable the read-only stdio server for the selected client. [Project catalog configuration](kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server).

## Setup

1. **Python environment.** Run `uv sync` once in the repository root. It reads `pyproject.toml` and `uv.lock` and creates `.venv`. Run every script and test with `uv run`, for example `uv run python -B scripts/package.py route mechanical-engineer`. Never run `pip`. Never create another virtual environment.
2. **Missing library.** Report a missing library. Do not install it.
3. **External programs.** The user runs `git` to clone the package repository before the binding.
4. **Libraries and licences.** `docling` 2.157.0: MIT. `owlrl` 7.6.2: W3C Software and Document License (W3C-20150513). `rdflib` 7.6.0: BSD-3-Clause.
5. **Libraries of other skills.** `tokenizers` (`skills/verified-improvement/logbook.py`), `openseespy` (`benchmarks/opensees_axial.py`) and `lammps` (`benchmarks/lammps_pair.py`) belong to other skills. `pyproject.toml` does not declare them.

## License

[MIT license](LICENSE). See the [source register](SOURCE-REGISTER.md) for attribution and original sources.

## Profiles

Choose a role from the [13-profile catalogue](profiles/README.md).

1. **Load a role.** “Load the mechanical engineer profile and wait.”
2. **Start a discussion.** “Use the mechanical engineer profile to review the evidence for this design decision.”
3. **Retrieve local knowledge.** “Use the mechanical engineer profile and Knowledge Search to find the procedure for this verification question.”

For direct profile routing from the repository root, use `uv run python -B scripts/package.py route mechanical-engineer`. It returns `mode: wait`. Add `--mode discussion` to load the discussion procedure or `--mode local-retrieval` to load Knowledge Search. See the [package commands and configuration](contracts/package.md) and [implementation plan](PLAN.md).

## Skills

1. [Engineering discussion](skills/engineering-discussion/SKILL.md) investigates a question with the selected profile and identifies the evidence needed for a decision.
2. [Engineering writing](skills/engineering-writing/SKILL.md) gives the shared format for plans, reports, summaries and technical replies.
3. [Engineering format](skills/engineering-format/SKILL.md) renders records such as requirements, decisions and verification reports from templates.
4. [Feature tolerances](skills/feature-tolerances/SKILL.md) records undefined and specified tolerances, preserves proposals separately and checks scalar observations against sourced limits.
5. [Knowledge search](skills/knowledge-search/SKILL.md) finds versioned procedures and checklists, then evaluates project observations against their source records.
6. [Knowledge curation](skills/knowledge-curation/SKILL.md) registers approved publisher material and builds and checks candidate snapshots for local use.
7. [Verified improvement](skills/verified-improvement/SKILL.md) records project-local decisions, failures and tests in a private logbook.

8. [Engineering controlled language](skills/engineering-controlled-language/SKILL.md) reviews authored English, runs located checks and inventories release review. See the [controlled-language operator guide](docs/controlled-language.md).
9. [Engineering router](skills/engineering-router/SKILL.md) loads before the other skills of the package and selects them for the request.
10. [Software engineering](skills/software-engineering/SKILL.md) selects software methods from the knowledge base with the software engineer profile and keeps each code fact with its file, line and commit.

The routing patch replay in Verified Improvement requires an original package from before the `route` command existed and a reviewed patch that introduces it.

## Examples

### Check a bore diameter

1. **Input.** Synthetic inspection value of `20.03 mm` and drawing limits of `19.95–20.05 mm`, inclusive.
2. **Instruction.** “Use Feature Tolerances to record the drawing limits and inspection value, then run the scalar comparison.”
3. **Expected result.** `WITHIN` for the supplied diameter. [Scalar record and checker](skills/feature-tolerances/SKILL.md#scalar-record-and-operation)

### Review verification readiness

1. **Input.** NASA verification preparation checklist `R-SEH-VERIFY-READY`, revision 1, snapshot `nasa-base-03`. Synthetic facts are article `unit A`, plan `VP-9/3`, and article availability `true`.
2. **Instruction.** “Use Knowledge Search to evaluate the pinned checklist for product verification preparation with these facts.”
3. **Expected result.** `UNKNOWN` at `procedure_approved`. Request the procedure approval record. [Encoded procedure example](skills/knowledge-search/SKILL.md)

### Record a test in a private project logbook

1. **Input.** An initialized private logbook and a synthetic test result.
2. **Command.** From the directory containing the skill files and the initialized `project-log`, append the result:

   ```sh
   echo '{"kind":"test","author":"tester","project":"project-A","case":"case-1","component":"intake","text":"Synthetic replay passed.","outcome":"pass"}' |
     uv run python -B skills/verified-improvement/logbook.py project-log append
   ```

3. **Expected result.** A stable `segment:ordinal` reference to the saved test record. [Logbook setup and commands](skills/verified-improvement/SKILL.md#project-local-log-for-skill-development)

## Related projects

Search the [CAD Models catalogue](https://leomrocha.github.io/cad-models/) for reusable parts, assemblies and drawings. Use the [3D CAD Modeling guides](https://leomrocha.github.io/3d-cad-modeling/) to inspect drawings, build geometry or translate model files.

[Engineering skills website](https://leomrocha.github.io/engineering-skills/)

## Engineering Skills 0.5.23

Extract the ZIP into a local directory. Run the commands below from that directory with Python 3 and SQLite FTS5 support. The package includes the common knowledge database and its readable JSON Lines export.

1. Select the architect procedure for offline retrieval with `uv run python -B scripts/package.py route architect --mode local-retrieval`.

2. Consult `kb/RESOURCES.md` for local resource lookup and evaluation commands. Preserve each selected revision, source edition and locator in the decision record.

3. Review `kb/engineering/registers/complete-source-register-0523.md` for publication coverage and `kb/engineering/registers/table-counts-0523.json` for table counts.

4. Keep project observations and owner approvals in project-local storage. A passing source-attribution check establishes agreement with the cited record within its stated scope.

5. Follow [manual validation](MANUAL-VALIDATION.md) to review the structural arithmetic and the saved software benchmarks. Run optional solver cases only when the owner selects them. Record the owner's decision in the review form.

## Project setup

The [multi-client project setup guide](installers/multiclient/README.md) covers installation, update, rollback, and disable for Engineering Skills 0.5.23. The [previous Codex CLI adapter](installers/codex-cli/README.md) documents the preceding setup candidate.
