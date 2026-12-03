# Review the basis for a reported confidence level

Resource `R-SPEC-26-COVERAGE`, revision 1.

Review the basis for a reported confidence level

Scope: expanded uncertainty confidence statement

Stage: expanded uncertainty confidence statement

Prerequisites: Review coverage factor record for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Return the confidence statement for supporting evidence.

Output: Retain the scoped confidence statement alongside the uncertainty.

Acceptance: Retain the scoped confidence statement alongside the uncertainty.

1. **item-coverage_factor_record** Review coverage factor record for this case.

   Applies when: expanded uncertainty confidence statement

   Input: coverage factor record

   Complete when: Record identifies coverage factor record.

   Linked step or source: coverage_factor_record

2. **item-level_record** Review level record for this case.

   Applies when: expanded uncertainty confidence statement

   Input: level record

   Complete when: Record identifies level record.

   Linked step or source: level_record

3. **item-confidence_basis** Review confidence basis for this case.

   Applies when: expanded uncertainty confidence statement

   Input: confidence basis

   Complete when: Record identifies confidence basis.

   Linked step or source: confidence_basis

4. **item-basis_reviewed** Review basis reviewed for this case.

   Applies when: expanded uncertainty confidence statement

   Input: basis reviewed

   Complete when: basis reviewed agrees with True.

   Linked step or source: basis_reviewed

interpretation: Report the coverage factor, approximate confidence level and basis for that confidence when reporting expanded uncertainty.

source_representation_url: https://www.bipm.org/documents/20126/2071204/JCGM_100_2008_E.pdf/cb0ef43f-baa5-11cf-3f85-4dcd86f77bd6

Source: JCGM, Evaluation of measurement data — Guide to the expression of uncertainty in measurement, JCGM 100:2008, first edition September 2008, corrected text, 7.2.3(d)–(e), reporting expanded uncertainty. https://www.bipm.org/documents/20126/2071204/JCGM_100_2008_E.pdf/cb0ef43f-baa5-11cf-3f85-4dcd86f77bd6
