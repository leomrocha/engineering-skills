---
name: engineering-format
description: Format a requirement, evidence record, engineering decision, verification report or execution status.
---

[Controlled-language operator workflows](../../docs/controlled-language.md).

Show the intention and result together at first glance. Follow the project’s form for the named reader and use. Keep each numbered item to one fact or action. Use the same component name throughout. State scope, conditions and units; mark a qualitative result as such. Cite the issuer and exact locator beside its claim. Label observations, source claims, assumptions, calculations, propositions, owner decisions and executed actions separately. Do not claim acceptance from a calculation. Use relative paths. Use a typed report view when the caller supplies structured result, progress, decision, inspection or diagnostic records. Preserve the legacy template path for records that use a Markdown template. Write "recorded" only for a fact that a named file contains.

## Compare reports when requested

Keep ordinary writing independent. Start the ordinary writer independently. The pipeline saves the caller’s structured findings once before rendering in the [comparison workflow](../../docs/reporting.md) alongside normal writing. Never reconstruct findings from prose. Show each finished document immediately and then both links with the common revision. Keep a known defect, its consequence and its check visible if the remedy remains unknown. Preserve prior reports and owner edits. If a path fails, identify its error and continue the other path. Leave optional drafting off unless the owner has authorized the disclosed provider, model, input and purpose.

For a project comparison, use the selected reader's section order and visible illustrations. A project can request a table of defects, consequences and proposed actions or checks. Keep source-backed captions with each image. Check both saved files for the required observations, units and illustration revisions. See [report selection and verification](../../docs/reporting.md#select-a-report-for-the-reader).

## Render a typed report view

Call `eng_sk report --view markdown` with a typed report JSON object on standard input. The project launcher reads owner and project visibility settings, validates the report and emits the Markdown view. From the source checkout, run `uv run --offline --no-sync python -B scripts/eng_sk.py report --view markdown < RECORD.json`. From a bound project, run `uv run --offline --no-sync python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py report --view markdown < RECORD.json`. The command's default `--view json` returns the complete structured result, section gaps and draft review checks.

Select one `view`: `result`, `progress`, `decision`, `inspection` or `diagnostic`. Supply a matching section kind and its structured `data`. Use the registered field names in [reporting.md](../../docs/reporting.md). Add `requested_fields` for an explicit field selection. Add `visibility` rules only for display. Visibility rules never create evidence or change a stored record.

Keep each source pointer pinned by kind, ID, revision or SHA-256 digest, and locator. Retain the source identity with claims that depend on it. A result view hides an `OPEN` assessment and an `UNDEFINED` tolerance by default. A `show` rule or explicit field request can display their supplied values; it cannot establish a physical verdict. A physical verdict needs a matching numeric result, applicable tolerance, matching applicability fields and units, and pinned assessment and tolerance evidence. The reporter checks accepted assessment and tolerance source kinds and requires an identified owner for an owner decision. A measurement source supplies a numeric result; it does not establish physical acceptability.

A `required_lookup` marks one section as dependent on specified source evidence. Supply an exact matching `evidence` pointer when the caller already provides the source. When evidence is absent, the reporter blocks that section and preserves other valid sections. The reporter performs no implicit catalog query. Run Knowledge Search under its own permissions, read the exact source provision and resubmit its pin.

The Markdown view writes successful sections to standard output and section errors to standard error. Exit status `0` means `RENDERED` or `REVIEW`; exit status `1` means `BLOCKED`; exit status `2` means invalid input or settings. Use JSON view when the caller needs machine-readable gap records and draft review checks.

## Render a legacy Markdown template

Set `SKILL_DIR` to the directory containing the active `SKILL.md`. In the source checkout, `SKILL_DIR` is `skills/engineering-format`. Run `uv run --offline --no-sync python -B "$SKILL_DIR/render.py" TEMPLATE RECORD.json` for an existing template record. Use the keys shown by the selected template.

The renderer renders a record that lacks a field. The text shows `(not supplied)` in place of the value. The section `Fields without a value in the record` names each absent field and the item that it affects, and standard error lists the same names. The section `Fields outside this template` shows each record field that the template does not name. The section `Notes on the record` names an evidence class outside the known classes. Add no value for an absent field.

An execution status has the column names `Wave`, `Name`, `Tasks executed here`, `Model` and `Status`. Set the optional record field `language` to `fr` only when the user asks for French column names. For a language without a template, the renderer uses the English template and a note names the language.

Use `render.py report RECORD.json` for the typed report path through the same bound project report policy and visibility settings. A copy of the skill without the package runs this path through `.engineering-skills/run.py` of the bound project. Without a bound project, the error names the command that binds one.

## Review the rendered record

Use [Engineering controlled language](../engineering-controlled-language/SKILL.md) by installed skill ID. If the client did not install the skill and the project has a verified runtime binding, resolve that ID from the project root with `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py resolve engineering-controlled-language`. Review the rendered revision. Preserve record keys, requested field order and columns, exact quotations, and executable syntax. Without the shared skill, use the result, evidence and structure checks above to review the rendered English.

A direct Format request owns one review of its rendered revision. For a Writing or Discussion request, pass the rendered output and applicable checks to the existing owner for the same request and revision.

When the caller requests parallel reports from one investigation, use the [comparison procedure](../../docs/reporting.md#run-one-investigation-and-compare-both-reports). Preserve the ordinary writer, both outputs and the common revision. Review literal omissions against each report. Keep renderer errors separate from engineering gaps.
