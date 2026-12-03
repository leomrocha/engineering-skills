# Determine whether unchanged requirements cover the expansion

Resource `R-SPEC-33-EXPANSION`, revision 1.

Determine whether unchanged requirements cover the expansion

Scope: ITS system expansion retaining an existing requirements set

Stage: ITS system expansion retaining an existing requirements set

Prerequisites: Review expansion need for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Add or revise requirements for uncovered needs.

Output: Retain the applicable baseline and the coverage evidence.

Acceptance: Retain the applicable baseline and the coverage evidence.

1. **item-expansion_need** Review expansion need for this case.

   Applies when: ITS system expansion retaining an existing requirements set

   Input: expansion need

   Complete when: Record identifies expansion need.

   Linked step or source: expansion_need

2. **item-baseline** Review baseline for this case.

   Applies when: ITS system expansion retaining an existing requirements set

   Input: baseline

   Complete when: Record identifies baseline.

   Linked step or source: baseline

3. **item-all_new_needs_covered** Review all new needs covered for this case.

   Applies when: ITS system expansion retaining an existing requirements set

   Input: all new needs covered

   Complete when: all new needs covered agrees with True.

   Linked step or source: all_new_needs_covered

interpretation: For an expansion, review whether existing requirements cover all new needs before deciding the original set suffices. Small scope alone does not justify skipping requirements review.

source_representation_url: https://ops.fhwa.dot.gov/seits/sections/section3/3_3_6.html

Source: FHWA, Systems Engineering for ITS, fourth generation, December 2022, 3.3.6, Tailoring This Step, paragraph on systems being expanded. https://ops.fhwa.dot.gov/seits/sections/section3/3_3_6.html
