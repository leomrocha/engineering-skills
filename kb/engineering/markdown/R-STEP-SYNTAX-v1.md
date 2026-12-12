# Select the STEP syntax diagnostic for basic exchange record review (Update 6)

Resource `R-STEP-SYNTAX`, revision 1.

Select the STEP syntax diagnostic for basic exchange record review (Update 6)

Scope: step_property_comparison

example: For unresolved references, inspect the referenced entity in a syntax report.

indexed_statement: The checker can flag missing attributes and unresolved references. Its scope excludes broader schema checks such as uniqueness and global rules.

inputs: STEP exchange file.

limits: Does not test uniqueness, global rules, physical geometry or full conformance. Discovery grants no execution authorization.

outputs: Basic attribute-count and unresolved-entity-reference diagnostics.

source_limit: Exchange review records only. The guide describes possible checks and does not require every STEP file to contain validation properties.

tool: NIST STEP File Analyzer and Viewer

tool_version: Guide Update 6; consult the installed version before use.

units: No physical unit for a syntax diagnostic.

Source: NIST, STEP File Analyzer and Viewer User Guide, Update 6, NIST AMS 200-10, June 2020, 7 Syntax Checker, p. 67. https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=930478
