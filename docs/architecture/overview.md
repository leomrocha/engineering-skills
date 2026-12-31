---
layout: default
title: Engineering Skills architecture
---

# How Engineering Skills handles a request

[Engineering Skills](https://leomrocha.github.io/engineering-skills/) › [Architecture and implementation](https://github.com/leomrocha/engineering-skills/blob/master/DOCUMENTATION.md#architecture-and-implementation)

State the requested decision or deliverable, project revision, permitted changes and decisions reserved for the project owner. A profile identifies the discipline. A skill supplies instructions for a task. The local runtime adds tools that a project can invoke.

![Engineering Skills context. The owner defines authority, the workflow consults project evidence and uses approved tools, and the owner receives the results.](engineering-context.svg)

**Figure 1.** The client supplies the request. The project keeps its engineering evidence and deliverables. The available connections depend on the installation and the permissions for this project.

[Detailed architecture diagrams](https://leomrocha.github.io/engineering-skills/architecture/detailed.html) · [Agent implementation guide](https://github.com/leomrocha/engineering-skills/blob/master/docs/architecture/agent-guide.md)

## Component map

![Engineering Skills components from client hooks and scripts to the runtime, project memory, knowledge collections and reports.](component-map.svg)

The router selects procedures. Command scripts enter the runtime through the project launcher. Task recall finds earlier work in private project records. The knowledge reader finds the source behind a rule. The planner checks applicable evidence even for a single route. A later observation can reopen a decision when the quantity and conditions match.

```mermaid
flowchart LR
    Request --> Scope[Scope and authority]
    Request -. suggestions .-> Planner
    Scope --> Goals[Route each requested outcome]
    Goals --> Disclosure[Give inline guidance or a scoped continuation]
    Disclosure --> Planner
    Evidence[Source passages and dated proofs] --> Planner
    Planner --> Review[Options and constraints]
    Review --> Choice[Owner decision]
    Choice --> Gate[Execution permission check]
    Gate --> Result[Observed result]
    Result --> Recheck[Compare quantity and conditions]
    Recheck --> Review
```

## Choose a setup

- **Individual skills.** Use the skills installer to make selected instructions and bundled helpers available to a client. Ask for the skill by name.
- **Project runtime.** Use project setup for a versioned runtime, the project launcher and managed guidance. Choose the permitted knowledge collections separately. Existing installations can adopt matching skill folders.
- **Native plugin.** Use the client marketplace for native plugin integration. Building the marketplace creates files. The client must register and enable the plugin. Configure one owner for each hook and command entry to avoid duplicates.

The [installation guide](https://github.com/leomrocha/engineering-skills/blob/master/reference/client-setup.md) covers the exact commands, upgrades and disabling a project setup. The project, plugin and current session can use different versions. A hook supplies startup guidance only when the host loads and trusts it. At session start the Claude plugin lists recorded work. The list grants no permission to resume it. Other clients can use `eng_sk recall`.

## Follow one request

> Review the inspection record against the current drawing limits. Identify the source records and leave the drawing unchanged.

1. **Route.** The engineering router selects the discipline and relevant procedures. The hook gives the instructions for the kind of work: here a review, with the edit of the drawing refused. A request to load a role alone waits for the task.
2. **Find evidence.** The project can use its records or query a configured knowledge collection through the Model Context Protocol (MCP). Keep source revisions and locators with each claim. A drawing limit needs the right feature, units, revision and boundary conditions.
3. **Reuse.** The Associative Memory and Retrieval Module returns scoped references for five memory roles: working (task state), episodic (verified cases, failures, reported work and stage results), semantic (documents and pinned knowledge evidence), procedural (procedures and scripts) and decision (rules, conflicts, routes and choices). Each candidate keeps its provenance and eligibility for each matching goal. The hook gives a shared reference once. An oversized result can use an expiring local continuation that the same project and session can open through CLI or action MCP. A previous comparison belongs to its original inputs. If only a limit changes, the measurement can still apply while the verdict needs a new comparison.
4. **Act within scope.** The tolerance tool can compare the supplied value and limits. The launcher can reuse a matching verified read-only calculation after checking its authority and pinned basis. A review leaves the product unchanged. An authorized operation through the launcher checks its own prerequisites and records an outcome.
5. **Read the result.** Look for the feature, observed value, applicable rule, result and source. Typed reports group claims by required evidence group and preserve missing groups and conflicts. For an edit, [declare the effect](../harness.md#verify-the-requested-effect) and compare the target readback with each expected value. A successful command can still leave the requested feature missing. If two revisions disagree, check which one governs. If the record omits the unit, the report should say which comparison depends on it. Independent work can continue.

## Compare two reports from one investigation

A caller that supports [report comparison](https://github.com/leomrocha/engineering-skills/blob/master/docs/reporting.md) can deliver the ordinary report and a separate file such as `README.pipeline.md`. Both use the same findings revision. Compare each decision, its evidence, the next action and any missing input. The owner chooses which wording to keep. If one file is missing, check that path’s error before repeating any engineering work.

## Inspect controls and recover work

In a project with a binding, run these read-only commands from the project root using its Python environment. Replace `REQUEST_ID` with the identifier of an existing launcher request.

```sh
python -B .engineering-skills/run.py scripts/eng_sk.py inspect
python -B .engineering-skills/run.py scripts/eng_sk.py status REQUEST_ID --detail task
python -B .engineering-skills/run.py scripts/eng_sk.py status REQUEST_ID --detail decisions
```

The first command reports the local configuration. The second shows the request's recorded state, relevant references and recovery information. The third lists each decision behind the request with its reason, and each source. Reading status never resumes execution. A plain chat turn may have no launcher request.

When source dimensions are missing, an authorized reconstruction can use a documented image-derived estimate where the available calibration and intended use support it. The result identifies the source, calculation, assumptions and unresolved uncertainty; it does not turn a comparable object into a measurement of the target.

If a command is absent from the chat menu, check the [operator controls](https://github.com/leomrocha/engineering-skills/blob/master/docs/harness.md#installation-and-controls). The launcher provides a terminal path independent of menu discovery. If evidence is missing, check which collection the project exposes and whether the reader reached the original source. Preserve existing results while resolving the affected input.

## Read workflow evidence

A project owner can turn on the optional event capture with `eng_sk capture on`. The launcher records submission, route, interaction, operation and use events in a private Markdown file under `_local/`. It turns corrections, failures and recoveries into entries of the project log. The project log counts repeated causes. The launcher makes no model request to capture, collect or summarize those events.

Run `python -B .engineering-skills/run.py scripts/eng_sk.py workflow-usage` to read aggregate capture and dispatch evidence. Add `--request-id REQUEST_ID` or `--goal-id GOAL_ID` to filter the report. The report links event IDs to matching current-session jobs and available procedure, goal and evidence references. It reports repeated causes, suspected duplicate checks, explicit completion mismatches and questions only when captured evidence supports them. It identifies missing coverage and log diagnostics; missing events do not prove that the corresponding activity did not happen. The command does not change request status or perform recovery. Read an individual request with `status REQUEST_ID --detail task`, then use its recorded recovery action as a separate operation. See [capture configuration and workflow usage](https://github.com/leomrocha/engineering-skills/blob/master/docs/harness.md#capture-workflow-evidence).

## Improve the project and its memory

Use `eng_sk /eng_sk_dreamon` for one improvement iteration. The [stage controls](../harness.md#improve-an-area-with-dreamon) separate capture, consolidation, analysis, proposals and implementation. The user alone can request repetition in the current manual launch. DreamOn links each captured failure to the private journal, distinguishes reported remedies from matching checks and writes local reports. An open proposal stops before implementation. A correction requires a specific owner grant.

With the legacy commands a user can turn on the improvement of an area with `eng_sk /eng_sk_dreamon area on AREA`. The areas are `engine`, `project`, `memory` and `knowledge`, and each one is off after an installation. `area run AREA` starts one iteration, and `area review` shows its proposals. The automatic mode collects events and compacts the project log. It sends no model request. See [the DreamOn commands](../harness.md#improve-an-area-with-dreamon).

## Know where work runs

The local controls, record lookup and typed report renderer run without asking another language model. The hosting chat uses its own model. Optional model dispatch requires a configured route and permission. It can send the selected request to an eligible service. Check the effective policy, destination and recorded use before relying on that route. Launcher records cover operations that use the launcher. A client can perform other actions outside it.

[Agent workflow and development procedure](https://github.com/leomrocha/engineering-skills/blob/master/docs/architecture/agent-guide.md) · [Knowledge collection setup](https://github.com/leomrocha/engineering-skills/blob/master/kb/RESOURCES.md) · [Report fields and visibility](https://github.com/leomrocha/engineering-skills/blob/master/docs/reporting.md)

The prompt interpretation validates the current-task receipt before it supplies writing context. Document selection reads the local pinned guide and checks template companions. The comparison path carries candidates to the existing report writer, and the typed report path accepts a response context while retaining an explicit view. These paths do not grant authorization or create documents.
