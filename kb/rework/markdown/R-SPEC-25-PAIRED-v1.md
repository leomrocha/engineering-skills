# Select the paired comparison and its difference convention

Resource `R-SPEC-25-PAIRED`, revision 1.

Select the paired comparison and its difference convention

Scope: before and after measurements on the same objects

Stage: before and after measurements on the same objects

Prerequisites: Review pair basis for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recover natural pairs or select a procedure for independent samples.

Output: Keep the object pairing and use within-pair differences for the comparison.

Acceptance: Keep the object pairing and use within-pair differences for the comparison.

1. **item-pair_basis** Review pair basis for this case.

   Applies when: before and after measurements on the same objects

   Input: pair basis

   Complete when: pair basis agrees with same measured object.

   Linked step or source: pair_basis

2. **item-difference** Review difference for this case.

   Applies when: before and after measurements on the same objects

   Input: difference

   Complete when: difference agrees with before minus after.

   Linked step or source: difference

interpretation: A paired comparison follows the same object between observations. Differences are first minus second; matching unrelated records by position does not supply a natural pair.

source_representation_url: https://www.itl.nist.gov/div898/handbook/prc/section3/prc311.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 7.3.1.1, Definition of paired comparisons; Basic statistics for the test. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
