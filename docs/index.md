---
layout: default
---

# Engineering skills

Check a measurement against a drawing, find the source of a requirement, or pick up a design review where you left it. Engineering Skills gives your AI assistant engineering procedures and keeps the evidence for each decision in your project.

## TLDR Install

From your project directory, select the skills and client you use:

```sh
npx skills add leomrocha/engineering-skills
```

Then tell your agent to use those skills.

For the local knowledge base and task recall, follow [Set up a client project](https://github.com/leomrocha/engineering-skills/blob/master/README.md#set-up-a-client-project). That setup adds the project launcher and connects it to a versioned runtime.

## First task: check a bore diameter

> Use Feature Tolerances. Drawing A specifies a bore diameter from 19.95 mm to 20.05 mm, inclusive. The inspection record gives 20.03 mm. Compare the measurement with the drawing limits and show which limits you used.

In this example, the comparison returns `WITHIN`. It applies to the measured diameter. To record the result, ask the assistant to append the drawing revision, limits, measurement and outcome to your initialized private project logbook. Keep the entry reference so you can reopen the original record.

## Architecture

![Engineering Skills components from client hooks and scripts to the runtime, project memory, knowledge collections and reports.](architecture/component-map.svg)

The router selects procedures. Command scripts enter the runtime through the project launcher. Task recall finds earlier work in private project records. The knowledge reader finds the source behind a rule.

![The project owner supplies the task and permissions. Engineering Skills selects procedures and consults project evidence.](architecture/engineering-context.svg)

Choose a **profile** for the discipline and a **skill** for the task. For example, a mechanical engineer can use Feature Tolerances to check a bore, then Engineering Format to write the inspection record. [Architecture and project setup](architecture/overview.html)

## Memory, recall and knowledge search

![Task recall follows project records. Knowledge search retrieves procedures and sources from enabled collections.](architecture/recall-and-knowledge.svg)

**Read a saved observation.** Use the logbook entry reference to reopen the measurement and its drawing revision.

**Resume a task.** Use its request ID to see earlier decisions, competing observations and references that need review after an input changes.

**Find a procedure.** Ask Knowledge Search for a checklist from an enabled collection. Use the source edition and locator to identify the procedure behind the result.

[Save and recall project evidence](memory-and-knowledge.html) · [Sources and design references](design-sources.html)

## Profiles

Choose a role from the [13-profile catalogue](https://github.com/leomrocha/engineering-skills/blob/master/profiles/README.md). For direct profile routing from the Engineering Skills checkout, use:

```sh
uv run --locked python -B scripts/package.py route mechanical-engineer
```

The command returns `mode: wait`. Add `--mode discussion` to load the discussion procedure or `--mode local-retrieval` to load Knowledge Search. See [package commands and configuration](https://github.com/leomrocha/engineering-skills/blob/master/contracts/package.md).

## Skills

1. [Engineering discussion](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-discussion/SKILL.md) investigates a question with the selected profile and identifies evidence for a decision.
2. [Engineering writing](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-writing/SKILL.md) gives the shared format for plans, reports, summaries and technical replies.
3. [Engineering format](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-format/SKILL.md) renders records such as requirements, decisions and verification reports from templates.
4. [Feature tolerances](https://github.com/leomrocha/engineering-skills/blob/master/skills/feature-tolerances/SKILL.md) records undefined and specified tolerances, preserves proposals separately and compares scalar observations with sourced limits.
5. [Knowledge search](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md) finds versioned procedures and checklists, then evaluates project observations against their source records.
6. [Knowledge curation](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-curation/SKILL.md) registers approved publisher material and builds and checks candidate snapshots for local use.
7. [Verified improvement](https://github.com/leomrocha/engineering-skills/blob/master/skills/verified-improvement/SKILL.md) records project-local decisions, failures and tests in a private logbook.
8. [Engineering controlled language](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-controlled-language/SKILL.md) reviews authored English, runs located checks and inventories release review. See the [controlled-language operator guide](https://github.com/leomrocha/engineering-skills/blob/master/docs/controlled-language.md).
9. [Engineering router](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-router/SKILL.md) loads before the other package skills and selects them for a request.
10. [Software engineering](https://github.com/leomrocha/engineering-skills/blob/master/skills/software-engineering/SKILL.md) selects software methods from the knowledge base with the software engineer profile and keeps each code fact with its file, line and commit.

The routing patch replay in Verified Improvement requires an original package from before the `route` command existed and a reviewed patch that introduces it.

### Knowledge search and project data

Knowledge Curation and Knowledge Search call the `kb/` commands through the project helper `.engineering-skills/run.py`. The project installer creates that helper and its runtime. The project owner designates the data root in the project configuration. Keep project observations and private editions in project-local storage.

The [multi-client project setup guide](https://github.com/leomrocha/engineering-skills/blob/master/installers/multiclient/README.md) covers project setup, update, rollback and disable. The [native plugin guide](https://github.com/leomrocha/engineering-skills/blob/master/installers/native/README.md) covers native Codex and Claude Code marketplace builds. The [project catalog configuration](https://github.com/leomrocha/engineering-skills/blob/master/kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server) describes read-only knowledge retrieval.

## Examples

#### Check a bore diameter

1. **Input.** Synthetic inspection value of `20.03 mm` and drawing limits of `19.95–20.05 mm`, inclusive.
2. **Instruction.** “Use Feature Tolerances to record the drawing limits and inspection value, then run the scalar comparison.”
3. **Expected result.** `WITHIN` for the supplied diameter. See the [scalar record and checker](https://github.com/leomrocha/engineering-skills/blob/master/skills/feature-tolerances/SKILL.md#scalar-record-and-operation).

#### Review verification readiness

1. **Input.** NASA verification preparation checklist `R-SEH-VERIFY-READY`, revision 1, snapshot `nasa-base-03`. Synthetic facts are article `unit A`, plan `VP-9/3`, and article availability `true`.
2. **Instruction.** “Use Knowledge Search to evaluate the pinned checklist for product verification preparation with these facts.”
3. **Expected result.** `UNKNOWN` at `procedure_approved`. Request the procedure approval record. See the [encoded procedure example](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md).

#### Record a test in a private project logbook

1. **Input.** An initialized private logbook and a synthetic test result.
2. **Command.** From the directory containing the skill files and initialized `project-log`, append the result:

   ```sh
   echo '{"kind":"test","author":"tester","project":"project-A","case":"case-1","component":"intake","text":"Synthetic replay passed.","outcome":"pass"}' |
     uv run python -B skills/verified-improvement/logbook.py project-log append
   ```

3. **Expected result.** A stable `segment:ordinal` reference to the saved test record. See [logbook setup and commands](https://github.com/leomrocha/engineering-skills/blob/master/skills/verified-improvement/SKILL.md#project-local-log-for-skill-development).

## Related projects

Search the [CAD Models catalogue](https://leomrocha.github.io/cad-models/) for reusable parts, assemblies and drawings. Use the [3D CAD Modeling guides](https://leomrocha.github.io/3d-cad-modeling/) to inspect drawings, build geometry or translate model files.

[Engineering Skills website](https://leomrocha.github.io/engineering-skills/)

Use [manual validation](https://github.com/leomrocha/engineering-skills/blob/master/MANUAL-VALIDATION.md) for the recorded arithmetic review and software benchmark checks. The [source register](https://github.com/leomrocha/engineering-skills/blob/master/SOURCE-REGISTER.md) identifies source material and attribution.

## License

Use the [MIT license](https://github.com/leomrocha/engineering-skills/blob/master/LICENSE). See the [source register](https://github.com/leomrocha/engineering-skills/blob/master/SOURCE-REGISTER.md) for attribution and original sources.
