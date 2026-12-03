# Use a run-sequence display to investigate a change in level

Resource `R-SPEC-25-RUN`, revision 1.

Use a run-sequence display to investigate a change in level

Scope: univariate stability in acquisition order

Stage: univariate stability in acquisition order

Prerequisites: Review ordering for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Restore the original order before judging a trend.

Output: Record the affected portion of the run for further review.

Acceptance: Record the affected portion of the run for further review.

1. **item-ordering** Review ordering for this case.

   Applies when: univariate stability in acquisition order

   Input: ordering

   Complete when: ordering agrees with acquisition order.

   Linked step or source: ordering

2. **item-response_unit** Review response unit for this case.

   Applies when: univariate stability in acquisition order

   Input: response unit

   Complete when: Record identifies response unit.

   Linked step or source: response_unit

3. **item-location_finding** Review location finding for this case.

   Applies when: univariate stability in acquisition order

   Input: location finding

   Complete when: Record identifies location finding.

   Linked step or source: location_finding

interpretation: Plot the response against acquisition index to examine location, variation, or isolated observations.

source_representation_url: https://www.itl.nist.gov/div898/handbook/eda/section3/eda33p.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 1.3.3.25, Definition and Questions. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
