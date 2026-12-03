# Engineering skills

This repository owns engineering personas, discipline procedures and the contracts used to request research, CAD, simulation and review. Start with the [12-profile catalogue](profiles/README.md) and [implementation plan](PLAN.md).

## Package structure and local resolution

The [package manifest](engineering-package.json) identifies the bundled profiles, skill and external catalogue operation. Use the [package commands and configuration](contracts/package.md) to resolve a component or build a local distribution. The [configuration example](contracts/config.example.json) maps providers, projects and evidence collections.

## Load a profile

From a chat with this checkout open, use the following instruction.

> Read skills/engineering-discussion/SKILL.md and “1. Mechanical engineer” in profiles/disciplines.md. Adopt that role and its described skills for this chat. Reply “Mechanical engineer profile loaded” and wait.

The profiles are Markdown specifications. Installable profile selection and executable engineering procedures are development items in the plan.

The package resolver includes the shared discussion procedure in each returned profile. For manual loading, read both documents in the instruction above.

## Engineering skills in this checkout

[Engineering writing](skills/engineering-writing/SKILL.md) gives the shared format for plans, reports, summaries and technical replies.

[Feature tolerances](skills/feature-tolerances/SKILL.md) records undefined and specified tolerances, preserves proposals separately and checks scalar observations against sourced limits.

## Existing skills in sibling repositories

These links use local sibling checkouts named `3dmodeling` and `cad-models`. Select the operation that matches the requested output.

| Operation | Owning skill |
|---|---|
| Find a reusable part, assembly or drawing | [CAD catalogue search](../cad-models/skills/cad-catalogue-search/SKILL.md) |
| Register source inputs and revisions | [CAD source intake](../3dmodeling/skills/cad-source-intake/SKILL.md) |
| Interpret a drawing or sketch | [CAD drawing inspection](../3dmodeling/skills/cad-drawing-inspection/SKILL.md) |
| Create, revise and check engineering geometry | [OpenCADStudio engineering](../3dmodeling/skills/cad-ocs-engineering/SKILL.md) |
| Organize parts, occurrences and model navigation | [CAD model navigation](../3dmodeling/skills/cad-model-navigation/SKILL.md) |
| Correct a source-linked feature or model metadata | [CAD model repair](../3dmodeling/skills/cad-model-repair/SKILL.md) |
| Convert CAD formats or translate editable model code | [CAD format translator](../3dmodeling/skills/cad-format-translator/SKILL.md) |
| Adapt an operation to a selected CAD application endpoint | [CAD MCP translator](../3dmodeling/skills/cad-mcp-translator/SKILL.md) |
| Prepare an interpreter for image inspection | [Optional OpenCV setup](../3dmodeling/skills/cad-opencv-setup/SKILL.md) |

See the [license](LICENSE) for the terms of this repository.
