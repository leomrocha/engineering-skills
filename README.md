# Engineering Skills

Engineering Skills gives an AI assistant procedures and tools for engineering work. Ask it to check a measurement against a drawing, find the source of a requirement, or write a technical report. With project setup, the assistant can also reopen earlier decisions and show which evidence it used.

## TLDR Install

From the project directory, run the installer. Select the assistant application and the skills to install.

```sh
npx skills add leomrocha/engineering-skills
```

Then tell the agent to use those skills.

### Check a bore diameter

For this example, select **Feature Tolerances** in the installer. Paste this request into the assistant:

> Use Feature Tolerances. Drawing A allows a bore diameter from 19.95 mm to 20.05 mm, inclusive. The inspection record gives 20.03 mm. Does the bore meet the drawing limits?

**Expected answer:** `WITHIN`. The example measurement of 20.03 mm falls between the two drawing limits.

[![Bore diameter on a millimetre scale. The 20.03 mm measurement falls inside the inclusive interval from 19.95 to 20.05 mm.](images/bore-diameter-check.svg)](skills/feature-tolerances/SKILL.md#scalar-record-and-operation)

## Contents

- [TLDR Install](#tldr-install)
  - [Check a bore diameter](#check-a-bore-diameter)
- [Architecture](#architecture)
- [Memory, recall and knowledge search](#memory-recall-and-knowledge-search)
- [Engineering language](#engineering-language)
- [Examples](#examples)
  - [Review verification readiness](#review-verification-readiness)
  - [Record a test in a private project logbook](#record-a-test-in-a-private-project-logbook)
- [Installation and use](#installation-and-use)
  - [Set up a client project](#set-up-a-client-project)
- [Technical details](#technical-details)
  - [Profiles](#profiles)
  - [Skills](#skills)
- [Documentation](#documentation)
- [Related projects and sources](#related-projects-and-sources)
- [License](#license)

## Architecture

The assistant follows the selected skill. A local script can do the calculation: in the bore example, the script compares the measured diameter with the drawing limits. A project with the runtime configured can also save the result or look up a source.

[![The assistant calls local tools. Scripts check project inputs. The knowledge reader opens enabled sources, and the project keeps its task records and reports.](images/engineering-skills-overview.png)](docs/architecture/detailed.md)

[Architecture overview](docs/architecture/overview.md) · [Diagrams of the assistant, tools and project data](docs/architecture/detailed.md)

## Memory, recall and knowledge search

**Resume earlier work.** A task ID leads back to the project's recorded decisions and observations. If the drawing changes, the assistant can trace which checks used the earlier revision. An exact logbook reference opens the original entry.

**Find a source.** Knowledge Search looks in the collections the project owner enables. It returns the procedure with its edition and section, so the reader can check the source.

[![Two paths: a task ID leads to earlier project decisions and observations. A procedure search leads to a source edition and section in an enabled collection.](images/recall-and-source-search.svg)](docs/memory-and-knowledge.md)

[Set up a client project](#set-up-a-client-project) · [Reopen a logbook entry, resume a task or find a checklist](docs/memory-and-knowledge.md)

## Engineering language

The writing and review skills use Simplified Technical English. They check the meaning of technical terms, name the actor and keep quantities, units and operating conditions with each claim. The reference for Simplified Technical English is ASD-STE100, Issue 9. [Controlled-language procedures and examples](docs/controlled-language.md)

The package also contains grammar models for French and German instructions. French examples cover infinitive commands and subject–verb agreement. German examples cover formal address and separable verbs. The language collection includes French, German, Italian and Portuguese writing references. The search study examines Multilingual E5 for finding text across languages. [Language sources and models](BIBLIOGRAPHY.md#controlled-language-and-multilingual-models)

## Examples

[Check a bore diameter](#check-a-bore-diameter) uses only the supplied drawing limits and measurement.

### Review verification readiness

1. **Input.** NASA verification preparation checklist `R-SEH-VERIFY-READY`, revision 1, snapshot `nasa-base-03`. Synthetic facts are article `unit A`, plan `VP-9/3`, and article availability `true`.
2. **Instruction.** “Use Knowledge Search to evaluate the pinned checklist for product verification preparation with these facts.”
3. **Expected result.** `UNKNOWN` at `procedure_approved`. Request the procedure approval record. See the [encoded procedure example](skills/knowledge-search/SKILL.md).

### Record a test in a private project logbook

1. **Input.** An initialized private logbook and a synthetic test result.
2. **Command.** From the directory containing the skill files and initialized `project-log`, append the result:

   ```sh
   echo '{"kind":"test","author":"tester","project":"project-A","case":"case-1","component":"intake","text":"Synthetic replay passed.","outcome":"pass"}' |
     uv run python -B skills/verified-improvement/logbook.py project-log append
   ```

3. **Expected result.** A stable `segment:ordinal` reference to the saved test record. See [logbook setup and commands](skills/verified-improvement/SKILL.md#project-local-log-for-skill-development).

## Installation and use

### General installation with Node.js and npx

The [TLDR install](#tldr-install) adds the selected skills to the assistant. For examples in architecture and software engineering, see [task prompts for the assistant](reference/client-setup.md#start-a-task-and-check-client-routing).

### Set up a client project

Set up the project runtime to keep task records, run local controls or search knowledge collections. The setup guide shows how to preview the files, review the plan and apply it. If the npx installer already added the skills, use `--adopt-installed` to reuse matching copies. Select the knowledge data root when the project needs database search.

[Project setup commands](reference/client-setup.md#set-up-a-client-project) · [Knowledge collection setup](kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server)

For native plugins, startup hooks, local commands and updates, see the [installation and client reference](reference/client-setup.md).

## Technical details

### Profiles

A profile defines the role the assistant takes on a task, such as architect or mechanical engineer. The [13-profile catalogue](profiles/README.md) lists the available roles. The [package reference](contracts/package.md) gives the commands for selecting a profile and a procedure.

### Skills

1. [Engineering discussion](skills/engineering-discussion/SKILL.md) investigates a question with the selected profile and identifies evidence for a decision.
2. [Engineering writing](skills/engineering-writing/SKILL.md) gives the shared format for plans, reports, summaries and technical replies.
3. [Engineering format](skills/engineering-format/SKILL.md) renders records such as requirements, decisions and verification reports from templates.
4. [Feature tolerances](skills/feature-tolerances/SKILL.md) records undefined and specified tolerances, preserves proposals separately and compares a measured value with the limits in its source.
5. [Knowledge search](skills/knowledge-search/SKILL.md) finds versioned procedures and checklists, then evaluates project observations against their source records.
6. [Knowledge curation](skills/knowledge-curation/SKILL.md) registers approved publisher material and builds and checks candidate snapshots for local use.
7. [Verified improvement](skills/verified-improvement/SKILL.md) records project-local decisions, failures and tests in a private logbook.
8. [Engineering controlled language](skills/engineering-controlled-language/SKILL.md) checks technical wording, identifies the passages that need attention and records which sections a release review covered. See the [controlled-language operator guide](docs/controlled-language.md).
9. [Engineering router](skills/engineering-router/SKILL.md) loads before the other package skills and selects them for a request.
10. [Software engineering](skills/software-engineering/SKILL.md) selects software methods from the knowledge base with the software engineer profile and keeps each code fact with its file, line and commit.

## Documentation

- [Documentation index](DOCUMENTATION.md)
- [Technical reference index](reference/technical.md)
- [Engineering resource catalogue](reference/engineering-resources.md)
- [Installation and client reference](reference/client-setup.md)
- [Project controls and task records](docs/harness.md)
- [Package commands and configuration](contracts/package.md)
- [Dependencies and licensing](reference/client-setup.md#dependencies-and-licensing)

## Related projects and sources

Search the [CAD Models catalogue](https://leomrocha.github.io/cad-models/) for reusable parts, assemblies and drawings. Use the [3D CAD Modeling guides](https://leomrocha.github.io/3d-cad-modeling/) to inspect drawings, build geometry or translate model files.

[Engineering Skills website](https://leomrocha.github.io/engineering-skills/)

[Bibliography and project inspirations](BIBLIOGRAPHY.md) · [Roadmap and direction](ROADMAP.md)

Use [manual validation](MANUAL-VALIDATION.md) for the recorded arithmetic review and software benchmark checks. The [source register](SOURCE-REGISTER.md) identifies source material and attribution.

## License

Use the [MIT license](LICENSE). See the [source register](SOURCE-REGISTER.md) for attribution and original sources.
