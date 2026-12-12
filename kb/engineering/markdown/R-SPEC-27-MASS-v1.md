# Replay the reported expanded uncertainty of the mass standard

Resource `R-SPEC-27-MASS`, revision 1.

Replay the reported expanded uncertainty of the mass standard

Scope: NIST TN 1297 first nominal mass example

Stage: NIST TN 1297 first nominal mass example

Prerequisites: Review std unc for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Use the original example inputs or open a separate calculation for the new measurement.

Output: The stated inputs reproduce the published uncertainty.

Acceptance: The stated inputs reproduce the published uncertainty.

1. **item-std_unc** Review std unc for this case.

   Applies when: NIST TN 1297 first nominal mass example

   Input: std unc

   Complete when: std unc agrees with 0.35.

   Linked step or source: std_unc

2. **item-factor** Review factor for this case.

   Applies when: NIST TN 1297 first nominal mass example

   Input: factor

   Complete when: factor agrees with 2.

   Linked step or source: factor

3. **item-expanded** Review expanded for this case.

   Applies when: NIST TN 1297 first nominal mass example

   Input: expanded

   Complete when: expanded agrees with 0.7.

   Linked step or source: expanded

interpretation: In the first mass example, a standard uncertainty of 0.35 mg multiplied by the reported coverage factor 2 gives 0.70 mg expanded uncertainty. The approximate confidence statement assumes an appropriate distribution.

source_representation_url: https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-7-reporting-uncertainty

Source: NIST, Guidelines for Evaluating and Expressing the Uncertainty of NIST Measurement Results, Technical Note 1297, 1994 edition, 7.3, first example for nominal 100 g standard. https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-7-reporting-uncertainty
