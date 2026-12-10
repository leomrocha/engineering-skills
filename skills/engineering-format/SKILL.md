---
name: engineering-format
description: Format a requirement, evidence record, engineering decision, verification report or execution status.
---

[Controlled-language operator workflows](../../docs/controlled-language.md).

Give the result first. Keep each numbered item to one fact or action. Use the same component name throughout. State scope, conditions and units; mark a qualitative result as such. Cite the issuer and exact locator beside its claim. Label observations, source claims, assumptions, calculations, propositions, owner decisions and executed actions separately. Do not claim acceptance from a calculation. Use relative paths. Render the requested template with uv run python -B "$PROJECT_ROOT/.agents/skills/engineering-format/render.py" TEMPLATE RECORD.json. From an installed project, use the project-root path shown above; from the original checkout, retain `skills/engineering-format/render.py`. Use the keys shown in its Markdown template. The rendered examples in examples/ use retrieved publisher records. Write "recorded" only for a fact that a named file contains.

## Review the rendered record

Use [Engineering controlled language](../engineering-controlled-language/SKILL.md) by installed skill ID. If the client did not install the skill and the project has a verified runtime binding, resolve that ID from the project root with `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py resolve engineering-controlled-language`. Review the rendered revision. Preserve record keys, requested field order and columns, exact quotations, and executable syntax. Without the shared skill, use the result, evidence and structure checks above to review the rendered English.

A direct Format request owns one review of its rendered revision. For a Writing or Discussion request, pass the rendered output and applicable checks to the existing owner for the same request and revision.
