# Keep the assumptions and observations from the four displays separate

Resource `R-SPEC-25-FOUR`, revision 1.

Keep the assumptions and observations from the four displays separate

Scope: four-plot review of a univariate measurement process

Stage: four-plot review of a univariate measurement process

Prerequisites: Review run finding for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Obtain all four findings before interpreting this review.

Output: Document the separate assumption findings and investigate each departure.

Acceptance: Document the separate assumption findings and investigate each departure.

1. **item-run_finding** Review run finding for this case.

   Applies when: four-plot review of a univariate measurement process

   Input: run finding

   Complete when: Record identifies run finding.

   Linked step or source: run_finding

2. **item-lag_finding** Review lag finding for this case.

   Applies when: four-plot review of a univariate measurement process

   Input: lag finding

   Complete when: Record identifies lag finding.

   Linked step or source: lag_finding

3. **item-histogram_finding** Review histogram finding for this case.

   Applies when: four-plot review of a univariate measurement process

   Input: histogram finding

   Complete when: Record identifies histogram finding.

   Linked step or source: histogram_finding

4. **item-normal_probability_finding** Review normal probability finding for this case.

   Applies when: four-plot review of a univariate measurement process

   Input: normal probability finding

   Complete when: Record identifies normal probability finding.

   Linked step or source: normal_probability_finding

interpretation: Sequence, lag, frequency and normal-probability views address distinct questions. The published case exhibits fixed location and scale but serial structure and a non-normal shape.

source_representation_url: https://www.itl.nist.gov/div898/handbook/eda/section3/eda3332.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 1.3.3.32, Definition and Sample Plot. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
