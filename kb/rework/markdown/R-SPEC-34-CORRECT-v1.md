# Match a corrected event against its original identity

Resource `R-SPEC-34-CORRECT`, revision 1.

Match a corrected event against its original identity

Scope: correction to a previously submitted bridge inspection event

Stage: correction to a previously submitted bridge inspection event

Prerequisites: Review replacement type for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Correct the event identity or provide the complete replacement record.

Output: Submit the complete correction under the preserved event key.

Acceptance: Submit the complete correction under the preserved event key.

1. **item-replacement_type** Review replacement type for this case.

   Applies when: correction to a previously submitted bridge inspection event

   Input: replacement type

   Complete when: replacement type agrees with original type.

   Linked step or source: replacement_type

2. **item-replacement_start** Review replacement start for this case.

   Applies when: correction to a previously submitted bridge inspection event

   Input: replacement start

   Complete when: replacement start agrees with original start.

   Linked step or source: replacement_start

3. **item-complete_event** Review complete event for this case.

   Applies when: correction to a previously submitted bridge inspection event

   Input: complete event

   Complete when: complete event agrees with True.

   Linked step or source: complete_event

interpretation: When correcting a previously submitted event, send a complete replacement event with the original type and begin date identifying the event.

source_representation_url: https://rosap.ntl.bts.gov/view/dot/62664/dot_62664_DS1.pdf

Source: FHWA, Specifications for the National Bridge Inventory, FHWA-HIF-22-017, March 2022, 6.2 Inspection Events, introduction, p. 222. https://rosap.ntl.bts.gov/view/dot/62664/dot_62664_DS1.pdf
