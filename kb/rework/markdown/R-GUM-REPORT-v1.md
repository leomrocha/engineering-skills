# Review a combined standard uncertainty report

Resource `R-GUM-REPORT`, revision 1.

Review a combined standard uncertainty report

Scope: combined_standard_report

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Applies when reporting combined standard uncertainty for a dimensional measurand. The field check does not evaluate the uncertainty budget.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: The fields are present and the standard uncertainty is nonnegative. The uncertainty budget remains a separate review.

1. **item-s1** Identify the measurand and its estimated value.

   Applies when: combined_standard_report

   Input: Statement of measurement result.

   Complete when: Measurand, estimate and unit are identified.

   Linked step or source: s1

2. **item-s2** Identify the combined standard uncertainty and unit.

   Applies when: combined_standard_report

   Input: Combined standard uncertainty statement.

   Complete when: Magnitude and unit are identified.

   Linked step or source: s2

indexed_statement: Define the measurand and give the estimate and combined standard uncertainty, identifying the unit of each.

source_limit: Applies when reporting combined standard uncertainty for a dimensional measurand. The field check does not evaluate the uncertainty budget.

Source: JCGM, Evaluation of measurement data — Guide to the expression of uncertainty in measurement, JCGM 100:2008, first edition September 2008, corrected text, 7.2.1(a)-(b). https://www.bipm.org/documents/20126/2071204/JCGM_100_2008_E.pdf/cb0ef43f-baa5-11cf-3f85-4dcd86f77bd6
