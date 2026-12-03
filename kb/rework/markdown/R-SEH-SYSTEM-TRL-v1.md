# Detect an unsupported system maturity claim

Resource `R-SEH-SYSTEM-TRL`, revision 1.

Detect an unsupported system maturity claim

Scope: initial system maturity review with a known TRL 2 element

Stage: initial system maturity review with a known TRL 2 element

Prerequisites: Identify the element and its assessed level.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Obtain the element or integration assessment.

Output: Refer the bounded assessment and integration history for expert review.

Acceptance: All named checks are supported in this project record.

1. **check-weak_element** Identify the element and its assessed level.

   Applies when: initial system maturity review with a known TRL 2 element

   Input: weak element

   Complete when: A pinned element assessment is available.

   Linked step or source: weak_element

2. **check-system_candidate_level** Compare the asserted system level with the level of the limiting element in this example.

   Applies when: initial system maturity review with a known TRL 2 element

   Input: system candidate level

   Complete when: No level above 2 is proposed in this bounded check.

   Linked step or source: system_candidate_level

3. **check-integration_review** Record the integration assessment before assigning a final level.

   Applies when: initial system maturity review with a known TRL 2 element

   Input: integration review

   Complete when: The review is identifiable.

   Linked step or source: integration_review

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, Appendix G, §G.4, Formal Process for Determining TRLs and Figure G.4-3, p. 213. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
