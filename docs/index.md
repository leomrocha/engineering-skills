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

Choose the skills and AI agent in the installer.

Then tell your agent to use those skills.

For work that uses the profile catalogue, package resolver or knowledge database, use the [full checkout](#use-the-full-checkout). Those resources live at the repository root.

## License

[MIT license](https://github.com/leomrocha/engineering-skills/blob/master/LICENSE). See the [source register](https://github.com/leomrocha/engineering-skills/blob/master/SOURCE-REGISTER.md) for attribution and original sources.

## Load a profile

Start with the [12-profile catalogue](https://github.com/leomrocha/engineering-skills/blob/master/profiles/README.md). From a chat with this checkout open, use the following instruction.

> Read skills/engineering-discussion/SKILL.md and “1. Mechanical engineer” in profiles/disciplines.md. Adopt that role and its described skills for this chat. Reply “Mechanical engineer profile loaded” and wait.

The package resolver includes the shared discussion procedure in each returned profile. For manual loading, read both documents in the instruction above.

## Examples

1. **Investigate a conveyor stop.** “Use the mechanical engineer profile. The belt stops intermittently. Which observations would distinguish belt slip from a drive trip?” The agent can use shaft speed, pulley motion and the trip record to identify what to measure next. [Mechanical engineer profile](https://github.com/leomrocha/engineering-skills/blob/master/profiles/disciplines.md)
2. **Check a bore against a drawing.** “Use the feature tolerances skill. Compare the measured bore diameter with the limits on this drawing revision. Leave the position tolerance undefined if the drawing gives none.” The result records the feature, units, limits, source and observation. [Tolerance record and checker](https://github.com/leomrocha/engineering-skills/blob/master/skills/feature-tolerances/SKILL.md#scalar-record-and-operation)
3. **Review a requirement.** “Show the source for this requirement and distinguish the stated limit from our proposed change.” Use the knowledge search skill to locate the source record and engineering format to write the requirement. [Knowledge search](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md) · [Requirement templates](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-format/SKILL.md)

## Engineering skills in this checkout

1. [Engineering discussion](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-discussion/SKILL.md) investigates a question with the selected profile and identifies the evidence needed for a decision.
2. [Engineering writing](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-writing/SKILL.md) gives the shared format for plans, reports, summaries and technical replies.
3. [Engineering format](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-format/SKILL.md) renders records such as requirements, decisions and verification reports from templates.
4. [Feature tolerances](https://github.com/leomrocha/engineering-skills/blob/master/skills/feature-tolerances/SKILL.md) records undefined and specified tolerances, preserves proposals separately and checks scalar observations against sourced limits.
5. [Knowledge search](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md) retrieves versioned engineering resources and their applicable procedures from a local collection.
6. [Knowledge curation](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-curation/SKILL.md) registers approved publisher material and checks a proposed local knowledge snapshot.
7. [Verified improvement](https://github.com/leomrocha/engineering-skills/blob/master/skills/verified-improvement/SKILL.md) replays a reviewed change to role selection on a clean package.

## Use the full checkout

Use a local checkout of this repository and Python 3.9 or later for the package resolver. From the repository root, run:

```sh
python3 scripts/package.py route mechanical-engineer
```

The result identifies the profile and returns `mode: wait`. To load its discussion procedure for a question, run:

```sh
python3 scripts/package.py route mechanical-engineer --mode discussion
```

The [package manifest](https://github.com/leomrocha/engineering-skills/blob/master/engineering-package.json) lists the distributed files. The [package commands and configuration](https://github.com/leomrocha/engineering-skills/blob/master/contracts/package.md) explain how to resolve an operation or build a local distribution. The [configuration example](https://github.com/leomrocha/engineering-skills/blob/master/contracts/config.example.json) maps providers, projects and evidence collections. See the [implementation plan](https://github.com/leomrocha/engineering-skills/blob/master/PLAN.md) for planned work.

## Related projects

Search the [CAD Models catalogue](https://leomrocha.github.io/cad-models/) for reusable parts, assemblies and drawings. Use the [3D CAD Modeling guides](https://leomrocha.github.io/3d-cad-modeling/) to inspect drawings, build geometry or translate model files.

| Operation | Owning skill |
|---|---|
| Find a reusable part, assembly or drawing | [CAD catalogue search](https://github.com/leomrocha/cad-models/blob/master/skills/cad-catalogue-search/SKILL.md) |
| Register source inputs and revisions | [CAD source intake](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-source-intake/SKILL.md) |
| Interpret a drawing or sketch | [CAD drawing inspection](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-drawing-inspection/SKILL.md) |
| Create, revise and check engineering geometry | [OpenCADStudio engineering](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-ocs-engineering/SKILL.md) |
| Organize parts, occurrences and model navigation | [CAD model navigation](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-model-navigation/SKILL.md) |
| Correct a source-linked feature or model metadata | [CAD model repair](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-model-repair/SKILL.md) |
| Convert CAD formats or translate editable model code | [CAD format translator](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-format-translator/SKILL.md) |
| Adapt an operation to a selected CAD application endpoint | [CAD MCP translator](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-mcp-translator/SKILL.md) |
| Prepare an interpreter for image inspection | [Optional OpenCV setup](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-opencv-setup/SKILL.md) |
