# Decide whether the stability review supports proceeding

Resource `R-SPEC-25-STABILITY`, revision 1.

Decide whether the stability review supports proceeding

Scope: time-ordered production stability assessment before capability

Stage: time-ordered production stability assessment before capability

Prerequisites: Review independent observations for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Investigate changes or extend the time-ordered observations before assessing capability.

Output: Proceed to assess other capability assumptions.

Acceptance: Proceed to assess other capability assumptions.

1. **item-independent_observations** Review independent observations for this case.

   Applies when: time-ordered production stability assessment before capability

   Input: independent observations

   Complete when: independent observations is at least 101.

   Linked step or source: independent_observations

2. **item-period_covers_relevant_process_variation** Review period covers relevant process variation for this case.

   Applies when: time-ordered production stability assessment before capability

   Input: period covers relevant process variation

   Complete when: period covers relevant process variation agrees with True.

   Linked step or source: period_covers_relevant_process_variation

3. **item-time_ordered_location_and_spread** Review time ordered location and spread for this case.

   Applies when: time-ordered production stability assessment before capability

   Input: time ordered location and spread

   Complete when: time ordered location and spread agrees with stable.

   Linked step or source: time_ordered_location_and_spread

interpretation: The graphical procedure asks for more than 100 independent observations across a sufficiently long period. Changes in level or spread over time undermine stability.

source_representation_url: https://www.itl.nist.gov/div898/handbook/ppc/section4/ppc45.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 3.4.5, Assessing Process Stability, graphical approach. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
