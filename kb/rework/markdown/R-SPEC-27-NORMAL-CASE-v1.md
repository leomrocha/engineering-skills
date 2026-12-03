# Determine whether the example supports transferring its confidence statement

Resource `R-SPEC-27-NORMAL-CASE`, revision 1.

Determine whether the example supports transferring its confidence statement

Scope: reuse of the distribution assumptions of TN 1297 example 1

Stage: reuse of the distribution assumptions of TN 1297 example 1

Prerequisites: Review factor for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Find a distributional basis for the new measurement.

Output: Retain the approximate confidence interpretation only with this basis.

Acceptance: Retain the approximate confidence interpretation only with this basis.

1. **item-factor** Review factor for this case.

   Applies when: reuse of the distribution assumptions of TN 1297 example 1

   Input: factor

   Complete when: factor agrees with 2.

   Linked step or source: factor

2. **item-normal_approximation_supported** Review normal approximation supported for this case.

   Applies when: reuse of the distribution assumptions of TN 1297 example 1

   Input: normal approximation supported

   Complete when: normal approximation supported agrees with True.

   Linked step or source: normal_approximation_supported

3. **item-standard_deviation_basis_supported** Review standard deviation basis supported for this case.

   Applies when: reuse of the distribution assumptions of TN 1297 example 1

   Input: standard deviation basis supported

   Complete when: standard deviation basis supported agrees with True.

   Linked step or source: standard_deviation_basis_supported

interpretation: The first worked mass example associates the expanded interval with approximately 95 percent confidence under its stated normal-distribution approximation; a factor of two alone does not justify transfer of that confidence.

source_representation_url: https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-7-reporting-uncertainty

Source: NIST, Guidelines for Evaluating and Expressing the Uncertainty of NIST Measurement Results, Technical Note 1297, 1994 edition, 7.3, first nominal 100 g mass example, distribution assumptions. https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-7-reporting-uncertainty
