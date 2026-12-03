# Locate the authoritative syntax diagnostic output for U6

Resource `R-SPEC-32-U6`, revision 1.

Locate the authoritative syntax diagnostic output for U6

Scope: STEP File Analyzer U6 spreadsheet-only review

Stage: STEP File Analyzer U6 spreadsheet-only review

Prerequisites: Review file identity for this case.

Exceptions: This branch reviews the Status-tab path. It does not establish comprehensive STEP conformance.

Stop: Obtain the Status results or the optional error log; a spreadsheet alone is inconclusive.

Output: Use the reviewed Status tab; the optional error log is a separate evidence route.

Acceptance: Use the reviewed Status tab; the optional error log is a separate evidence route.

1. **item-file_identity** Review file identity for this case.

   Applies when: STEP File Analyzer U6 spreadsheet-only review

   Input: file identity

   Complete when: Record identifies file identity.

   Linked step or source: file_identity

2. **item-reviewed_output** Review reviewed output for this case.

   Applies when: STEP File Analyzer U6 spreadsheet-only review

   Input: reviewed output

   Complete when: reviewed output agrees with Status tab.

   Linked step or source: reviewed_output

interpretation: Syntax diagnostics are reported in the Status tab or the optional error log. Their absence in the spreadsheet is insufficient evidence about syntax.

source_representation_url: https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=930478

Source: NIST, STEP File Analyzer and Viewer User Guide, Update 6, NIST AMS 200-10, June 2020, 7 Syntax Checker, p. 67, results in Status tab and optional log. https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=930478
