# Select the STEP syntax diagnostic for basic exchange record review (Update 7)

Resource `R-STEP7-SYNTAX`, revision 1.

Select the STEP syntax diagnostic for basic exchange record review (Update 7)

Scope: step_property_comparison

example: For unresolved references, inspect the referenced entity in a syntax report.

indexed_statement: Basic diagnostics cover attribute counts and unresolved entity references. Uniqueness and global schema rules are outside the checker’s coverage.

inputs: STEP exchange file.

limits: Does not test uniqueness, global rules, physical geometry or full conformance. Discovery grants no execution authorization.

outputs: Basic attribute-count and unresolved-entity-reference diagnostics.

source_limit: Exchange review records only. The guide describes possible checks and does not require every STEP file to contain validation properties.

tool: NIST STEP File Analyzer and Viewer

tool_version: Guide Update 7; consult the installed version before use.

units: No physical unit for a syntax diagnostic.

Source: NIST, STEP File Analyzer and Viewer User Guide, Update 7, NIST AMS 200-12, October 2021, 7 Syntax Checker, p. 70. https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=933550
