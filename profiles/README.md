# Engineering personas, specialties and skills

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

Working design, 23 November 2026. The first development objective is a mechanical engineering discussion profile. The later stages extend the same design to other professions, evidence retrieval, engineering software and local knowledge bases.

## Profile catalogue

| Order in the catalogue | Profile | First question the profile owns |
|---|---|---|
| 1 | [Mechanical engineer](disciplines.md) | What must the machine, product or process accomplish over its operating life? |
| 2 | [Architect](disciplines.md) | How should the building and its site support the activities and people in the brief? |
| 3 | [Civil engineer](disciplines.md) | How will the works interact with the terrain, network, catchment and services? |
| 4 | [Structural engineer](disciplines.md) | How will the structure carry loads and maintain stability at each stage? |
| 5 | [Research clerk](evidence.md) | Which source answers the exact question under the stated conditions? |
| 6 | [Knowledge-base curator](evidence.md) | How can another person retrieve this evidence and trace its use after a revision? |
| 7 | [CAD expert](specialists.md) | Which representation and features must the model preserve for the intended operation? |
| 8 | [Simulation expert](specialists.md) | What must be predicted, with what physical model, and how can the prediction be tested? |
| 9 | [Independent technical reviewer](specialists.md) | Does an independent examination support the specified claim for this revision? |
| 10 | [Electrical engineer](disciplines.md) | How should power be supplied, distributed, protected and controlled through the operating cycle? |
| 11 | [Electronics engineer](disciplines.md) | How will the circuit acquire, process or deliver the required signal or power? |
| 12 | [Building construction engineer](disciplines.md) | How can the works be constructed, inspected and commissioned in sequence? |
| 13 | [Software engineer](disciplines.md) | What must the software do, on which platform, and which evidence shows that a revision does it? |

## How profiles and skills load

Load the [engineering discussion procedure](../skills/engineering-discussion/SKILL.md) with the selected persona.

1. **Select a persona by the decision.** In discussion, identify the asset, question and requested outcome. The persona supplies the professional viewpoint, its responsibilities, the evidence it would consider and the decisions it can propose. Explain the answer directly when the supplied information suffices. Record a design choice as an author decision only when the author makes it.
2. **Select a specialty by the phenomenon or work product.** A request to diagnose a shaking machine starts with mechanical engineering. A vibration spectrum can call for machinery dynamics. An uncertain foundation movement can call for a structural assessment. Load only the descriptions and references required for the selected work.
3. **Select a mode by the requested action.** Discussion produces an explanation, alternatives or a bounded question. Local retrieval reads existing evidence. Online research acquires evidence within the authorized search. Knowledge-base construction registers and indexes sources. Calculation, CAD, simulation and technical review each produce their own checked result. A discussion may describe the next operation without running it.
4. **Specify an executable skill by its contract.** Give the skill a readable name, activation condition, required input and source revisions, units or coordinate frame where relevant, procedure, output, check and failure behavior. Define required software or MCP operations at the skill level. This lets a persona discuss the work even when the software is absent.
5. **Delegate a question with a return condition.** One agent can load several skills in sequence. For a swarm, the originating profile supplies the decision, artifact revision, exact question, permitted action, inputs and expected evidence. The receiving specialist returns an answer with its conditions and checks. The originating profile reconciles the findings, identifies disagreement and presents the decision to the author.

The [software delivery responsibilities](disciplines.md#software-delivery-responsibilities) define six ways to ask the software engineer profile for scoped work. Preserve the selected responsibility, its vocabulary revision and the author's authorization separately.

For work involving a feature tolerance, load [Feature tolerances](../skills/feature-tolerances/SKILL.md). The project retains each requirement, proposal and observation.

## Development sequence and checks

| Stage | Work product | Demonstration for the stage |
|---|---|---|
| 1. Mechanical discussion | Mechanical profile and its specialties, exercised on new design, fault investigation and modification | Given each case, the agent identifies the decision, reasons about alternatives and requests the observation that would change its recommendation. |
| 2. Other initial professional profiles | Architect, civil engineer, then structural engineer | Given the same building alteration, each profile produces its own engineering question, input request, deliverable and interface with the other two. |
| 3. Research and records | Online and local clerk modes with a shared source and claim record | Given conflicting values from two manuals, recover the value for the specified variant and edition, including the original locator. |
| 4. Technical operations | CAD operation selection, simulator operation, independent review and discipline-specific procedures | Reopen a CAD handoff and measure its required features. Run a versioned simulator reference case and compare the requested quantity with an independent result. |
| 5. Local knowledge bases | Source register, vector retrieval, knowledge graph and dependency queries | Recover a source passage by meaning. Starting from a superseded drawing revision, list the affected design revisions through explicit graph edges. |
| 6. Standards and compliance | Edition and jurisdiction records, applicability decisions, executable checks and review | Reproduce a bounded assessment for one design revision. Trace it to the governing provision and project evidence, including any exception. |

Electrical, electronics and building construction use the same discussion and skill contracts. Their profile details are included so mechanical, architectural, civil and structural work can name those interfaces from the beginning.

## Source and project boundaries

The existing modeling implementation supplies reusable CAD operations. Its catalogue and selection procedure describe the available operations and reuse order. CAD skill catalogue (`3dmodeling/skills/README.md`) · Modeling operation selection (`3dmodeling/docs/modeling-operation-selection.md`). The paths that start with `3dmodeling/` belong to an external repository beside the project. This package does not hold these files. When the repository is absent, name the missing procedure in the reply, and write no replacement under its name.

The supplied BMAD documentation is a design reference for the idea of role-based profiles. The procedures in this catalogue are proposals for the engineering skill set. [BMAD documentation](https://docs.bmad-method.org/).

### Role and discussion routing

For a role-only request, run `uv run python -B scripts/package.py route mechanical-engineer`, acknowledge the selected role and wait. Keep the role ID in the caller's session. For a subsequent discussion request, pass that ID with `--mode discussion` and use the returned procedure. Switching roles replaces the ID in that session. Both routes only read bundled instructions. Provider work requires a separate request and authorization.
