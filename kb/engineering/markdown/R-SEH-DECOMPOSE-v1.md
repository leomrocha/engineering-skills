# Trace a function through the product breakdown

Resource `R-SEH-DECOMPOSE`, revision 1.

Trace a function through the product breakdown

Scope: functional decomposition review

Stage: functional decomposition review

Prerequisites: Pin the top-level requirement.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Return the incomplete flow to the allocation owner.

Output: Trace the allocated function through the operating sequence.

Acceptance: All named checks are supported in this project record.

1. **check-requirement** Pin the top-level requirement.

   Applies when: functional decomposition review

   Input: requirement

   Complete when: A requirement is identified.

   Linked step or source: requirement

2. **check-function_allocation** Locate the function and its assigned element.

   Applies when: functional decomposition review

   Input: function allocation

   Complete when: The allocation identifies both.

   Linked step or source: function_allocation

3. **check-io_and_interface** Identify inputs, outputs and function interfaces.

   Applies when: functional decomposition review

   Input: io and interface

   Complete when: A functional flow is available.

   Linked step or source: io_and_interface

4. **check-failure_consequence** Describe the consequence of failure of this function.

   Applies when: functional decomposition review

   Input: failure consequence

   Complete when: A consequence is recorded.

   Linked step or source: failure_consequence

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §4.3.1.2, Functional Analysis, p. 64. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
