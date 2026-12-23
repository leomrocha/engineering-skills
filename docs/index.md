---
layout: default
---

# Engineering skills

This repository owns engineering personas, discipline procedures and the contracts used to request research, CAD, simulation and review. Choose a profile for the engineering question and a skill for the work you want the agent to do. Project evidence, calculations and decisions stay in the project where the work takes place.

## TLDR Install

From your project directory, run:

```sh
npx skills add leomrocha/engineering-skills
```

Choose the skills and client in the installer. This installs the selected skill folders. To use the local launcher and a versioned project runtime, follow the [project setup instructions](https://github.com/leomrocha/engineering-skills/blob/master/README.md#set-up-a-client-project). For native integration see the [plugin instructions](https://github.com/leomrocha/engineering-skills/blob/master/README.md#register-a-native-codex-or-claude-code-plugin). Choose one owner for startup hooks and command entries.

Read [How Engineering Skills handles a request](architecture/overview.html) for the architecture diagram, task controls, memory and recovery. The [agent guide](https://github.com/leomrocha/engineering-skills/blob/master/docs/architecture/agent-guide.md) maps the runtime to its procedures.

## License

[MIT license](https://github.com/leomrocha/engineering-skills/blob/master/LICENSE). See the [source register](https://github.com/leomrocha/engineering-skills/blob/master/SOURCE-REGISTER.md) for attribution and original sources.

## Profiles

Choose a role from the [13-profile catalogue](https://github.com/leomrocha/engineering-skills/blob/master/profiles/README.md).

1. **Load a role.** “Load the mechanical engineer profile and wait.”
2. **Start a discussion.** “Use the mechanical engineer profile to review the evidence for this design decision.”
3. **Retrieve local knowledge.** “Use the mechanical engineer profile and Knowledge Search to find the procedure for this verification question.”

For direct profile routing from the repository root, use `uv run python -B scripts/package.py route mechanical-engineer`. It returns `mode: wait`. Add `--mode discussion` to load the discussion procedure or `--mode local-retrieval` to load Knowledge Search. See the [package commands and configuration](https://github.com/leomrocha/engineering-skills/blob/master/contracts/package.md).

## Skills

1. [Engineering discussion](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-discussion/SKILL.md) investigates a question with the selected profile and identifies the evidence needed for a decision.
2. [Engineering writing](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-writing/SKILL.md) gives the shared format for plans, reports, summaries and technical replies.
3. [Engineering format](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-format/SKILL.md) renders records such as requirements, decisions and verification reports from templates.
4. [Feature tolerances](https://github.com/leomrocha/engineering-skills/blob/master/skills/feature-tolerances/SKILL.md) records undefined and specified tolerances, preserves proposals separately and checks scalar observations against sourced limits.
5. [Knowledge search](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md) finds versioned procedures and checklists, then evaluates project observations against their source records.
6. [Knowledge curation](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-curation/SKILL.md) registers approved publisher material and builds and checks candidate snapshots for local use.
7. [Verified improvement](https://github.com/leomrocha/engineering-skills/blob/master/skills/verified-improvement/SKILL.md) records project-local decisions, failures and tests in a private logbook.
8. [Software engineering](https://github.com/leomrocha/engineering-skills/blob/master/skills/software-engineering/SKILL.md) selects software methods from the knowledge base with the software engineer profile and keeps each code fact with its file, line and commit.

The [Engineering Router](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-router/SKILL.md) selects relevant procedures. [Controlled Language](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-controlled-language/SKILL.md) supports drafting and review. The [launcher reference](https://github.com/leomrocha/engineering-skills/blob/master/docs/harness.md) explains the command families, project policy, task status, optional dispatch and conflict notices.

The routing patch replay in Verified Improvement requires an original package from before the `route` command existed and a reviewed patch that introduces it.

## Examples

### Check a bore diameter

1. **Input.** Synthetic inspection value of `20.03 mm` and drawing limits of `19.95–20.05 mm`, inclusive.
2. **Instruction.** “Use Feature Tolerances to record the drawing limits and inspection value, then run the scalar comparison.”
3. **Expected result.** `WITHIN` for the supplied diameter. [Scalar record and checker](https://github.com/leomrocha/engineering-skills/blob/master/skills/feature-tolerances/SKILL.md#scalar-record-and-operation)

### Review verification readiness

1. **Input.** NASA verification preparation checklist `R-SEH-VERIFY-READY`, revision 1, snapshot `nasa-base-03`. Synthetic facts are article `unit A`, plan `VP-9/3`, and article availability `true`.
2. **Instruction.** “Use Knowledge Search to evaluate the pinned checklist for product verification preparation with these facts.”
3. **Expected result.** `UNKNOWN` at `procedure_approved`. Request the procedure approval record. [Encoded procedure example](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md)

### Record a test in a private project logbook

1. **Input.** An initialized private logbook and a synthetic test result.
2. **Command.** From the directory containing the skill files and the initialized `project-log`, append the result:

   ```sh
   echo '{"kind":"test","author":"tester","project":"project-A","case":"case-1","component":"intake","text":"Synthetic replay passed.","outcome":"pass"}' |
     uv run python -B skills/verified-improvement/logbook.py project-log append
   ```

3. **Expected result.** A stable `segment:ordinal` reference to the saved test record. [Logbook setup and commands](https://github.com/leomrocha/engineering-skills/blob/master/skills/verified-improvement/SKILL.md#project-local-log-for-skill-development)

## Related projects

Search the [CAD Models catalogue](https://leomrocha.github.io/cad-models/) for reusable parts, assemblies and drawings. Use the [3D CAD Modeling guides](https://leomrocha.github.io/3d-cad-modeling/) to inspect drawings, build geometry or translate model files.
