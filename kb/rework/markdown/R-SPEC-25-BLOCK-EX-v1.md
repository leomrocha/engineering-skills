# Replay the scope of the published blocked comparison

Resource `R-SPEC-25-BLOCK-EX`, revision 1.

Replay the scope of the published blocked comparison

Scope: published SHEESLE2.DAT weld-method example

Stage: published SHEESLE2.DAT weld-method example

Prerequisites: Review plants for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the data rather than generalizing a result to all blocks.

Output: Retain the reported direction and the two exceptions in the case summary.

Acceptance: Retain the reported direction and the two exceptions in the case summary.

1. **item-plants** Review plants for this case.

   Applies when: published SHEESLE2.DAT weld-method example

   Input: plants

   Complete when: plants agrees with 2.

   Linked step or source: plants

2. **item-speeds** Review speeds for this case.

   Applies when: published SHEESLE2.DAT weld-method example

   Input: speeds

   Complete when: speeds agrees with 2.

   Linked step or source: speeds

3. **item-shifts** Review shifts for this case.

   Applies when: published SHEESLE2.DAT weld-method example

   Input: shifts

   Complete when: shifts agrees with 3.

   Linked step or source: shifts

4. **item-favorable_blocks** Review favorable blocks for this case.

   Applies when: published SHEESLE2.DAT weld-method example

   Input: favorable blocks

   Complete when: favorable blocks agrees with 10.

   Linked step or source: favorable_blocks

5. **item-total_blocks** Review total blocks for this case.

   Applies when: published SHEESLE2.DAT weld-method example

   Input: total blocks

   Complete when: total blocks agrees with 12.

   Linked step or source: total_blocks

interpretation: In the reported dataset method 2 had a lower rate in 10 out of the 12 combinations of plant, speed and shift. This result belongs to those observations.

source_representation_url: https://www.itl.nist.gov/div898/handbook/eda/section3/eda333.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 1.3.3.3, Sample Plot and Discussion, weld method example. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
