# Check whether the planned design covers all corner combinations

Resource `R-SPEC-25-FACTORIAL`, revision 1.

Check whether the planned design covers all corner combinations

Scope: six distinct two-level factors full factorial corner coverage

Stage: six distinct two-level factors full factorial corner coverage

Prerequisites: Review factor count for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Identify the missing corners or review the intended fractional design.

Output: Record full corner coverage; address center points separately.

Acceptance: Record full corner coverage; address center points separately.

1. **item-factor_count** Review factor count for this case.

   Applies when: six distinct two-level factors full factorial corner coverage

   Input: factor count

   Complete when: factor count agrees with 6.

   Linked step or source: factor_count

2. **item-levels_per_factor** Review levels per factor for this case.

   Applies when: six distinct two-level factors full factorial corner coverage

   Input: levels per factor

   Complete when: levels per factor agrees with 2.

   Linked step or source: levels_per_factor

3. **item-distinct_corner_combinations** Review distinct corner combinations for this case.

   Applies when: six distinct two-level factors full factorial corner coverage

   Input: distinct corner combinations

   Complete when: distinct corner combinations agrees with 64.

   Linked step or source: distinct_corner_combinations

interpretation: Six two-level factors require 64 distinct corner combinations for a full factorial. Repeats and added center points do not fill missing corners.

source_representation_url: https://www.itl.nist.gov/div898/handbook/pri/section3/pri334.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 5.3.3.4, Full factorial designs, six-factor example. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
