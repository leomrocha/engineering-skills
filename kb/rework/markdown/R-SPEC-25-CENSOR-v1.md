# Classify the surviving unit at a fixed test end

Resource `R-SPEC-25-CENSOR`, revision 1.

Classify the surviving unit at a fixed test end

Scope: fixed-duration nonrepairable reliability test, surviving unit

Stage: fixed-duration nonrepairable reliability test, surviving unit

Prerequisites: Review stopping rule for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Correct the censoring label or choose the classification for the actual stopping rule.

Output: Record the observed run time and censoring indicator.

Acceptance: Record the observed run time and censoring indicator.

1. **item-stopping_rule** Review stopping rule for this case.

   Applies when: fixed-duration nonrepairable reliability test, surviving unit

   Input: stopping rule

   Complete when: stopping rule agrees with fixed elapsed time.

   Linked step or source: stopping_rule

2. **item-unit_status** Review unit status for this case.

   Applies when: fixed-duration nonrepairable reliability test, surviving unit

   Input: unit status

   Complete when: unit status agrees with survived to test end.

   Linked step or source: unit_status

3. **item-observation** Review observation for this case.

   Applies when: fixed-duration nonrepairable reliability test, surviving unit

   Input: observation

   Complete when: observation agrees with right censored at test end.

   Linked step or source: observation

interpretation: When time is fixed in advance, each unit still running at the end supplies a right-censored observation at that time. Its ultimate lifetime is unknown.

source_representation_url: https://www.itl.nist.gov/div898/handbook/apr/section1/apr131.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 8.1.3.1, Censored Type I Data. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
