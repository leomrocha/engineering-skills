# Compare two settings within matched experimental blocks

Resource `R-SPEC-25-BLOCK`, revision 1.

Compare two settings within matched experimental blocks

Scope: factor comparison with shared nuisance-factor combinations

Stage: factor comparison with shared nuisance-factor combinations

Prerequisites: Review comparison for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Restore the common block conditions before comparing settings.

Output: Report the direction of the difference by block and record exceptions.

Acceptance: Report the direction of the difference by block and record exceptions.

1. **item-comparison** Review comparison for this case.

   Applies when: factor comparison with shared nuisance-factor combinations

   Input: comparison

   Complete when: comparison agrees with within blocks.

   Linked step or source: comparison

2. **item-conditions** Review conditions for this case.

   Applies when: factor comparison with shared nuisance-factor combinations

   Input: conditions

   Complete when: Record identifies conditions.

   Linked step or source: conditions

3. **item-response_unit** Review response unit for this case.

   Applies when: factor comparison with shared nuisance-factor combinations

   Input: response unit

   Complete when: Record identifies response unit.

   Linked step or source: response_unit

interpretation: Compare settings of the factor of interest within each combination of nuisance-factor levels before judging the consistency of an effect.

source_representation_url: https://www.itl.nist.gov/div898/handbook/eda/section3/eda333.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 1.3.3.3, Definition and Discussion. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
