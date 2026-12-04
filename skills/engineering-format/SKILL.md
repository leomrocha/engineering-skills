---
name: engineering-format
description: Format a requirement, evidence record, engineering decision, verification report or execution status.
---

Give the result first. Keep each numbered item to one fact or action. Use the same component name throughout. State scope, conditions and units; mark a qualitative result as such. Cite the issuer and exact locator beside its claim. Label observations, source claims, assumptions, calculations, propositions, owner decisions and executed actions separately. Do not claim acceptance from a calculation. Use relative paths. Render the requested template with python -B "$PROJECT_ROOT/.agents/skills/engineering-format/render.py" TEMPLATE RECORD.json. From an installed project, use the project-root path shown above; from the original checkout, retain `skills/engineering-format/render.py`. Use the keys shown in its Markdown template. The rendered examples in examples/ use retrieved publisher records.
