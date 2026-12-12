# Review expanded uncertainty reporting

Resource `R-TN-U`, revision 1.

Review expanded uncertainty reporting

Scope: nist_expanded

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Check the expanded-uncertainty reporting option when NIST policy applies. Combined standard uncertainty is an alternative.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: The selected reporting convention and its coverage factor are documented. Evaluate the non-two-factor explanation separately when applicable.

1. **item-s1** Identify that the report uses expanded uncertainty.

   Applies when: nist_expanded

   Input: Report uncertainty convention and quantity.

   Complete when: Convention is expanded uncertainty.

   Linked step or source: s1

2. **item-s2** Locate the coverage factor.

   Applies when: nist_expanded

   Input: Expanded uncertainty statement and factor.

   Complete when: The report identifies the coverage factor used.

   Linked step or source: s2

3. **item-s3** If the factor differs from two, locate the explanation or published reference.

   Applies when: nist_expanded

   Input: Report rationale or reference.

   Complete when: A non-two factor has a documented explanation or reference.

   Linked step or source: s3

indexed_statement: When reporting expanded uncertainty U, include its coverage factor k. Alternatively report combined standard uncertainty.

source_limit: Check the expanded-uncertainty reporting option when NIST policy applies. Combined standard uncertainty is an alternative.

Source: NIST, Guidelines for Evaluating and Expressing the Uncertainty of NIST Measurement Results, Technical Note 1297, 1994 edition, 7.1, reporting options. https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-7-reporting-uncertainty
